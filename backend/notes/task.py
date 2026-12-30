import logging
import random
import re
import traceback
import unicodedata
from datetime import timedelta
import httpx
from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from notes.models import (
    Quiz, Question, FailedTask, KnowledgePoint, QuestionKnowledgePoint,
)
from notes.progress import publish_progress

logger = logging.getLogger(__name__)


def _touch_heartbeat(quiz_id: int) -> None:
    """更新任务心跳时间，供「看门狗」判断任务是否卡死。"""
    Quiz.objects.filter(id=quiz_id).update(heartbeat_at=timezone.now())


def _set_progress(quiz, stage: str, done: int, total: int, message: str = '') -> None:
    """保存进度到数据库，并广播给 SSE。"""
    payload = {'stage': stage, 'done': done, 'total': total, 'message': message}
    try:
        Quiz.objects.filter(id=quiz.id).update(progress=payload)
    except Exception as e:
        logger.warning("写入进度失败 quiz=%s: %s", quiz.id, e)
    publish_progress(quiz.id, payload)


def _retry_countdown(retries: int) -> int:
    """指数退避 + 随机抖动：60s、120s、240s，各自再加 0~30s 随机。

    退避：越失败等得越久，给下游恢复时间。
    抖动：把同时失败的任务打散，避免它们在同一秒集体重试（惊群）。
    """
    return 60 * (2 ** retries) + random.randint(0, 30)


def _fail_quiz(quiz, message, *, exc=None, task_id=None, retries=0):
    """把测验标记为失败，并把这次失败写入 DLQ（failed_task 表）留档。

    只更新仍处于 processing 的记录：测验若已被用户取消/删除，不能把它写回库里。
    """
    updated = Quiz.objects.filter(id=quiz.id, status='processing').update(
        status='failed', error_message=message,
    )
    if not updated:
        logger.info("测验 %s 已被取消或删除，跳过失败标记", quiz.id)
        return
    quiz.status = 'failed'
    quiz.error_message = message
    _set_progress(quiz, 'failed', 0, 1, message)

    try:
        FailedTask.objects.create(
            task_name='notes.task.generate_quiz',
            task_id=task_id,
            args=[quiz.id],
            kwargs={},
            error=str(exc) if exc else message,
            traceback=traceback.format_exc() if exc else '',
            retries=retries,
            status='pending',
        )
    except Exception as record_err:  # 记录失败不能掩盖原始失败
        logger.error("写入失败任务记录失败: %s", record_err)


def _call_ai_service_sync(url: str, payload: dict, headers: dict) -> dict:
    """同步调用 AI 服务，避免 Celery Worker 内的事件循环冲突"""
    with httpx.Client(timeout=httpx.Timeout(10.0, read=120.0)) as client:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        return response.json()


# ===== 题干去重与知识点模糊匹配 =====

_STEM_STRIP_RE = re.compile(r'[\s\u3000\W_]+', re.UNICODE)
# 只剥离明确的编号前缀："第3章 / 1. / 二、"；避免误伤 "3NF" 这类以数字开头的名称
_KP_NUM_PREFIX = re.compile(
    r'^\s*(?:[（(][0-9一二三四五六七八九十]+[）)]'
    r'|第[0-9一二三四五六七八九十]+[章节部分条点题]'
    r'|[0-9]+[.、:：)）]|[一二三四五六七八九十]+[.、:：)）])\s*'
)
_KP_PUNCT_RE = re.compile(r'[\s\u3000·•,，。.、:：;；!！?？\-—_/\\（）()\[\]【】{}<>《》"“”\'‘’#*]+')


def _norm_stem(stem: str) -> str:
    """题干指纹：去掉空白与标点后比较，避免标点差异被当作新题。"""
    return _STEM_STRIP_RE.sub('', (stem or '')).lower()


def _is_duplicate_stem(stem: str, existing_norm: set[str]) -> bool:
    key = _norm_stem(stem)
    if not key:
        return True
    if key in existing_norm:
        return True
    # 互为包含（如题干多了"下列关于……"）视为重复；过短不做包含判断避免误杀
    if len(key) >= 12:
        for ex in existing_norm:
            if ex and (key in ex or ex in key):
                return True
    return False


def _norm_kp(name: str) -> str:
    """知识点名称归一化：全半角、空白、标点、编号前缀差异都忽略。"""
    text = unicodedata.normalize('NFKC', (name or '').strip())
    text = _KP_NUM_PREFIX.sub('', text)
    text = _KP_PUNCT_RE.sub('', text)
    return text.lower()


def _resolve_kp(name, kp_entries):
    """把模型输出的知识点名映射到已有知识点。

    kp_entries: [(kp, normalized_name)]。
    1) 归一化后完全相等；2) 唯一包含匹配（如"进程调度算法" vs "进程调度"）。
    多个候选时不猜，交给后续补标兜底。
    """
    key = _norm_kp(name)
    if not key:
        return None
    for kp, norm in kp_entries:
        if norm and norm == key:
            return kp
    if len(key) < 2:
        return None
    candidates = [kp for kp, norm in kp_entries if len(norm) >= 2 and (key in norm or norm in key)]
    if len(candidates) == 1:
        return candidates[0]
    return None


_QUESTION_TYPE_CHOICES = ('single', 'multiple', 'true_false')


def _sanitize_question(q_data):
    """入库前逐题校验并规范化；结构不合法返回 None（跳过而不是让任务抛异常）。"""
    if not isinstance(q_data, dict):
        return None
    stem = str(q_data.get('stem') or '').strip()
    qtype = q_data.get('question_type') or 'single'
    options = q_data.get('options')
    answer = str(q_data.get('answer') or '').strip().upper()
    if len(stem) < 5 or qtype not in _QUESTION_TYPE_CHOICES or not isinstance(options, list):
        return None
    options = [str(o).strip() for o in options]
    expected = 2 if qtype == 'true_false' else 4
    if len(options) != expected or any(not o for o in options):
        return None
    letters = ''.join(sorted(set(ch for ch in answer if 'A' <= ch <= 'Z')))
    allowed = set('ABCDEFGHIJKLMNOPQRSTUVWXYZ'[:expected])
    if not letters or not set(letters).issubset(allowed):
        return None
    if qtype == 'multiple':
        if not 2 <= len(letters) <= 3:
            return None
    elif len(letters) != 1:
        return None
    return {
        'stem': stem,
        'options': options,
        'answer': letters,
        'explanation': str(q_data.get('explanation') or '').strip(),
        'question_type': qtype,
        'kp': str(q_data.get('kp') or '').strip(),
    }


def mark_failed_tasks_replayed(quiz_id: int) -> int:
    """重试测验时把该测验对应的待处理失败任务留档标记为已重放。"""
    updated = 0
    pending = FailedTask.objects.filter(
        status='pending', task_name='notes.task.generate_quiz'
    )
    for item in pending:
        args = item.args or []
        if args and args[0] == quiz_id:
            item.status = 'replayed'
            item.save(update_fields=['status'])
            updated += 1
    return updated


def _assign_kps_via_ai(stems, kp_entries, trace_id):
    """对未能匹配的题目调用 AI 补标接口，返回与 stems 对齐的知识点列表（可能为 None）。"""
    if not stems or not kp_entries:
        return [None] * len(stems)
    url = settings.AI_SERVICE_URL + '/api/v1/ai/assign-kp'
    headers = {
        'Authorization': f'Bearer {settings.AI_SERVICE_TOKEN}',
        'Content-Type': 'application/json',
        'X-Trace-Id': trace_id,
    }
    payload = {
        'questions': list(stems),
        'knowledge_points': [kp.name for kp, _ in kp_entries],
    }
    try:
        data = _call_ai_service_sync(url, payload, headers)
    except Exception as e:
        logger.warning("知识点补标调用失败（不影响出题）: %s", e)
        return [None] * len(stems)
    labels = data.get('labels') or []
    result = []
    for i in range(len(stems)):
        label = labels[i] if i < len(labels) else ''
        result.append(_resolve_kp(label, kp_entries) if label else None)
    return result


@shared_task(bind=True,max_retries=3)
def generate_quiz(self, quiz_id:int, trace_id:str=''):
    try:
        quiz=Quiz.objects.select_related('note').get(id=quiz_id)
    except Quiz.DoesNotExist:
        logger.error(f"Quiz with id {quiz_id} 不存在")
        return
    
    if quiz.status != 'processing':
        logger.warning(f'Quiz {quiz_id} 状态为{quiz.status}，无需重新生成')
        return
    note=quiz.note
    if not note or not note.content_plain or len(note.content_plain)<20:
        _fail_quiz(quiz, '笔记内容过短')
        return

    # 记录心跳：任务开始处理（看门狗据此判断任务是否卡死）
    _touch_heartbeat(quiz.id)

    # 先抽取知识点（失败不影响出题；正文未变则跳过；正文改过会重新抽取）
    _set_progress(quiz, 'analyzing', 0, 1, '正在抽取知识点')
    try:
        from notes.kp import extract_and_store_kps
        kp_count = extract_and_store_kps(note, trace_id)
        if kp_count:
            logger.info("已为笔记 %s 抽取并更新 %s 个知识点关联", note.id, kp_count)
    except Exception as e:
        logger.warning("知识点抽取失败（不影响出题）: %s", e)

    _set_progress(quiz, 'generating', 0, quiz.question_count or 1, '正在调用 AI 服务')

    # 准备调用 FastAPI
    ai_service_url = settings.AI_SERVICE_URL + '/api/v1/ai/generate-quiz'
    # 准备请求头
    headers = {
        'Authorization': f'Bearer {settings.AI_SERVICE_TOKEN}',
        'Content-Type': 'application/json',
        'X-Trace-Id': trace_id,
    }
    # 准备请求体（带上知识点，便于模型给每道题标注 kp）
    kp_list = list(KnowledgePoint.objects.filter(note_links__note=note))
    kp_names = [kp.name for kp in kp_list]
    # 该笔记已出过的题干：提示模型避开，入库前再校验一次
    existing_stems = list(
        Question.objects.filter(quiz__note=note, quiz__user=note.user)
        .exclude(quiz_id=quiz_id)
        .order_by('-id')
        .values_list('stem', flat=True)[:200]
    )
    payload = {
        'content': note.content_plain,
        'count': quiz.question_count,
        'knowledge_points': kp_names,
        'question_types': quiz.question_types or ['single'],
        'type_plan': quiz.question_type_plan or [],
        'exclude_stems': existing_stems[:40],
        # 让 AI 服务在分块生成过程中按题发布进度（已生成 x/N 题）
        'progress_quiz_id': quiz.id,
    }
    try:
        data = _call_ai_service_sync(ai_service_url, payload, headers)
    except httpx.ConnectError as e:
        logger.error(f"无法连接到AI服务，请确认FastAPI已启动: {e}")
        try:
            self.retry(exc=e, countdown=_retry_countdown(self.request.retries))
        except self.MaxRetriesExceededError:
            _fail_quiz(quiz, 'AI服务连接失败，请检查服务是否运行',
                       exc=e, task_id=self.request.id, retries=self.request.retries)
            return
    except httpx.ReadTimeout as e:
        logger.error(f"AI服务响应超时: {e}")
        try:
            self.retry(exc=e, countdown=_retry_countdown(self.request.retries))
        except self.MaxRetriesExceededError:
            _fail_quiz(quiz, 'AI服务响应超时，请稍后重试',
                       exc=e, task_id=self.request.id, retries=self.request.retries)
            return
    except httpx.HTTPStatusError as e:
        # FastAPI 内部已重试过，HTTP 错误视为最终失败，不再重试
        detail = '未知错误'
        try:
            detail = e.response.json().get('detail', e.response.text)
        except Exception:
            detail = e.response.text or f'HTTP {e.response.status_code}'
        logger.error(f"AI服务返回错误 {e.response.status_code}: {detail}")
        _fail_quiz(quiz, f'AI 生成失败：{detail}',
                   exc=e, task_id=self.request.id, retries=self.request.retries)
        return
    except Exception as e:
        logger.error(f"调用AI服务未知异常: {str(e)}")
        try:
            self.retry(exc=e, countdown=_retry_countdown(self.request.retries))
        except self.MaxRetriesExceededError:
            _fail_quiz(quiz, f'生成失败：{str(e)}',
                       exc=e, task_id=self.request.id, retries=self.request.retries)
            return
    
    questions_data=data.get('questions',[])
    if not questions_data:
        _fail_quiz(quiz, 'ai服务返回空数据',
                   task_id=self.request.id, retries=self.request.retries)
        return

    # 任务可能耗时较久：落库前确认测验仍存在且仍在生成中（用户可能已取消/删除）
    if not Quiz.objects.filter(id=quiz_id, status='processing').exists():
        logger.info("测验 %s 已被取消或删除，放弃保存题目", quiz_id)
        return

    # 逐题校验结构 + 过滤与已有题目重复的题：不合法或重复的跳过而非让保存阶段抛异常
    existing_norm = {_norm_stem(s) for s in existing_stems}
    kept, dup_count, invalid_count = [], 0, 0
    for raw in questions_data:
        q_data = _sanitize_question(raw)
        if q_data is None:
            invalid_count += 1
            continue
        if _is_duplicate_stem(q_data['stem'], existing_norm):
            dup_count += 1
            continue
        kept.append(q_data)
    if invalid_count:
        logger.warning("跳过 %s 道结构不合法的题目 quiz=%s", invalid_count, quiz_id)
    if dup_count:
        logger.info("过滤掉 %s 道与已有题目重复的题 quiz=%s", dup_count, quiz_id)
    if not kept:
        if invalid_count and not dup_count:
            reason = '生成的题目格式不合法，请重新生成'
        elif invalid_count and dup_count:
            reason = '生成的题目无效或与已有题目重复，请换一组重新生成'
        else:
            reason = '生成的题目与已有题目重复，请换一组重新生成'
        _fail_quiz(quiz, reason,
                   task_id=self.request.id, retries=self.request.retries)
        return

    _set_progress(quiz, 'saving', 0, len(kept), f'正在校验并保存题目（共 {len(kept)} 题）')

    # 知识点匹配：先归一化/包含匹配，未匹配的再批量调 AI 补标
    kp_entries = [(kp, _norm_kp(kp.name)) for kp in kp_list]
    resolved = []
    unmatched_idx = []
    for i, q_data in enumerate(kept):
        kp = _resolve_kp(q_data.get('kp') or '', kp_entries)
        resolved.append(kp)
        if kp is None:
            unmatched_idx.append(i)
    if unmatched_idx and kp_entries:
        labels = _assign_kps_via_ai(
            [kept[i].get('stem', '') for i in unmatched_idx], kp_entries, trace_id
        )
        for i, kp in zip(unmatched_idx, labels):
            resolved[i] = kp
    matched_count = sum(1 for kp in resolved if kp is not None)
    if matched_count < len(kept):
        logger.warning("有 %s 道题的知识点未能匹配到题库", len(kept) - matched_count)

    # 用行锁 + 条件检查落库：与「取消/删除生成中的测验」互斥，避免已删除的测验被写回
    with transaction.atomic():
        locked = Quiz.objects.select_for_update().filter(id=quiz_id, status='processing').first()
        if locked is None:
            logger.info("测验 %s 在保存前已被取消或删除，放弃保存", quiz_id)
            return
        saved = 0
        for q_data, kp in zip(kept, resolved):
            question = Question.objects.create(
                quiz=locked,
                stem=q_data['stem'],
                options=q_data['options'],
                answer=q_data['answer'],
                explanation=q_data['explanation'],
                question_type=q_data['question_type'],
            )
            if kp is not None:
                QuestionKnowledgePoint.objects.get_or_create(question=question, kp=kp)
            saved += 1
            _set_progress(quiz, 'saving', saved, len(kept), f'正在保存第 {saved}/{len(kept)} 题')
        # 以实际入库题数为准（质量门控/去重后可能少于请求数）
        locked.question_count = saved
        locked.status = 'completed'
        locked.heartbeat_at = timezone.now()
        locked.save(update_fields=['question_count', 'status', 'heartbeat_at'])

    _set_progress(quiz, 'done', saved, saved, f'生成完成，共 {saved} 题')
    logger.info('Quiz %s 生成完成,实际入库 %s 题（请求 %s 题）', quiz_id, saved, payload['count'])


# ===== 看门狗：回收卡死的生成任务 =====
@shared_task
def reap_stuck_quizzes():
    """定期扫描：状态仍是 processing、但心跳早已过期的任务，判定为卡死并标记失败。

    这是最后一道「对账」机制：无论任务因为什么原因没有收尾，
    都不能让一条测验永远停在「生成中」。
    """
    # 防多实例并发执行（存在多个 beat 时，同一时刻只让一个跑）
    if not cache.add('watchdog:reap_stuck_quizzes', '1', timeout=120):
        return 0

    threshold = timezone.now() - timedelta(minutes=settings.QUIZ_STUCK_MINUTES)
    stuck = Quiz.objects.filter(status='processing').filter(
        Q(heartbeat_at__lt=threshold)
        | Q(heartbeat_at__isnull=True, created_at__lt=threshold)
    )
    count = stuck.update(
        status='failed',
        error_message='任务超时或丢失，已由看门狗自动回收',
    )
    if count:
        logger.warning('看门狗回收了 %s 个卡死任务', count)
    return count
