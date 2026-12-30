import csv
import io
import json
import os
import re
import secrets
import uuid
import zipfile
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.db import IntegrityError, connection, transaction
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import viewsets,permissions,filters,status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView
from config.throttles import GenerateQuizRateThrottle, AdaptiveQuizRateThrottle
from users.security import StreamTicketRateThrottle
from django_filters.rest_framework import DjangoFilterBackend
from .models import (
    Note, Notebook, NoteVersion, Quiz, Question, WrongQuestion, QuizAttempt,
    UserKPMastery, QuestionKnowledgePoint, ReviewSchedule, KnowledgePoint,
)
from django.db.models import Count, Exists, Max, OuterRef, Prefetch, Q, Sum, Window
from .mastery import update_mastery, mastery_confidence, confidence_label
from .srs import update_review_schedule
from .utils import md_to_plain_text
from .grading import (
    grade_answer, diagnose_answer, partial_score, build_breakdown, normalize_answer,
)
from .variants import shuffle_question_options, inverse_option_letter_map
from .practice import prune_stale_practice_quizzes


def _create_practice_quiz(user, note=None, question_count=0, idempotency_key=None):
    """创建临时练习卷并顺带惰性清理该用户的陈旧练习卷。"""
    prune_stale_practice_quizzes(user=user)
    return Quiz.objects.create(
        note=note, user=user, question_count=question_count,
        status='completed', is_practice=True,
        idempotency_key=idempotency_key,
    )


def _csv_safe_cell(value):
    """对以 = + - @ Tab CR 开头的单元格加单引号，避免 Excel 公式注入。"""
    if value is None:
        return ''
    text = str(value)
    return "'" + text if text.startswith(('=', '+', '-', '@', '\t', '\r')) else text


def _get_or_create_default_import_notebook(user):
    """事务内以用户行锁串行化默认「导入笔记」创建，避免并发导入产生多个同名本。"""
    type(user).objects.select_for_update().get(pk=user.pk)
    notebook = Notebook.objects.filter(user=user, name='导入笔记').order_by('id').first()
    if notebook is not None:
        return notebook
    max_pos = Notebook.objects.filter(user=user).aggregate(Max('position'))['position__max']
    return Notebook.objects.create(user=user, name='导入笔记', position=(max_pos if max_pos is not None else -1) + 1)


def _find_idempotent_quiz(user, idem_key, idem_cache_key):
    """查找该幂等键对应的已有测验：缓存优先，数据库兜底。"""
    if idem_cache_key:
        cached_id = cache.get(idem_cache_key)
        if cached_id:
            quiz = Quiz.objects.filter(id=cached_id, user=user).first()
            if quiz is not None:
                return quiz
    quiz = Quiz.objects.filter(user=user, idempotency_key=idem_key).first()
    if quiz is not None and idem_cache_key:
        cache.set(idem_cache_key, quiz.id, 86400)
    return quiz


def _active_review_schedules(user, now):
    """到期复习排程：排除所属笔记或笔记本已移入回收站（或无所属笔记）的题目。"""
    return ReviewSchedule.objects.filter(
        user=user,
        due_at__lte=now,
        question__quiz__note__is_deleted=False,
        question__quiz__note__notebook__is_deleted=False,
    )


def _existing_attempt_payload(existing):
    """幂等命中时返回首次提交结果（不含可变的题目最新内容，保持历史快照口径）。"""
    return {
        'attempt_id': existing.id,
        'score': existing.score,
        'total': existing.total,
        'correct_rate': existing.correct_rate,
        'answers_detail': existing.answers_detail,
        'breakdown': existing.breakdown,
        'mastery_changes': existing.mastery_changes,
        'duration_seconds': existing.duration_seconds,
    }
from .serializers import (NoteListSerializer,NotebookSerializer,NoteCreateUpdateSerializer,
                          NoteDetailSerializer,NoteVersionSerializer,normalize_tags,MAX_TAGS,MAX_TAG_LENGTH,
                          GenerateQuizSerializer,QuizListSerializer,QuizStatusSerializer,
                          QuestionSerializer,SubmitAnswerSerializer,QuizAttemptSerializer,WrongQuestionSerializer,QuestionWithAnswerSerializer,
                          QuestionUpdateSerializer,validate_question_payload)
from .task import generate_quiz, mark_failed_tasks_replayed

class NotebookViewSet(viewsets.ModelViewSet):
    serializer_class=NotebookSerializer  
    permission_classes=[permissions.IsAuthenticated] 
    filter_backends=[filters.SearchFilter,filters.OrderingFilter]  # 添加搜索和排序功能
    search_fields=['name']  # 按照笔记名称搜索
    ordering_fields=['created_at','name']

    # 自定义查询集，只返回当前用户创建的笔记
    def get_queryset(self):
        # 用 annotate 一次算出笔记数，避免序列化时逐本 count（N+1）
        # 默认按用户自定义 position 排序（重排后立即生效）；OrderingFilter 带 ordering 参数时再覆盖
        return (Notebook.objects.filter(user=self.request.user)
                .annotate(_note_count=Count('notes'))
                .order_by('position', 'created_at'))

    # 创建笔记时，自动添加当前用户，并排到列表末尾
    def perform_create(self, serializer):
        last = Notebook.objects.filter(user=self.request.user).order_by('-position').values_list('position', flat=True).first()
        serializer.save(user=self.request.user, position=(last + 1) if last is not None else 0)

    def perform_destroy(self, instance):
        """软删除：笔记本与其中笔记一起进回收站（保留可恢复）。"""
        now = timezone.now()
        Note.all_objects.filter(notebook=instance, is_deleted=False).update(
            is_deleted=True, deleted_at=now)
        instance.is_deleted = True
        instance.deleted_at = now
        instance.save(update_fields=["is_deleted", "deleted_at"])

    @action(detail=False, methods=['post'], url_path='reorder')
    def reorder(self, request):
        """按传入的 id 顺序重排当前用户的笔记本。"""
        ids = request.data.get('ids')
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            return Response({'detail': 'ids 必须是整数数组'}, status=status.HTTP_400_BAD_REQUEST)
        own = {nb.id: nb for nb in Notebook.objects.filter(user=request.user)}
        if set(ids) != set(own.keys()):
            return Response({'detail': '笔记本列表已变化，请刷新后重试'}, status=status.HTTP_400_BAD_REQUEST)
        for idx, nb_id in enumerate(ids):
            nb = own[nb_id]
            if nb.position != idx:
                nb.position = idx
                nb.save(update_fields=['position'])
        return Response({'detail': '排序已保存'})


class NotePagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 50

class NoteViewSet(viewsets.ModelViewSet):
    permission_classes=[permissions.IsAuthenticated]
    pagination_class=NotePagination
    # 检索改由 MySQL 全文索引承担（见 get_queryset），不再用 SearchFilter 的 LIKE
    filter_backends=[DjangoFilterBackend]
    filterset_fields=['notebook']  # 按照笔记本过滤
    SEARCH_SQL = "MATCH(notes.title, notes.content_plain) AGAINST (%s IN BOOLEAN MODE)"

    ORDERING_MAP = {
        'pinned': ('-is_pinned', '-updated_at'),
        'updated': ('-updated_at',),
        'created': ('-created_at',),
        'title': ('title',),
    }

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx['search'] = (self.request.query_params.get('search') or '').strip()
        return ctx

    def get_queryset(self):
        qs = Note.objects.filter(user=self.request.user).select_related('notebook')
        tag = (self.request.query_params.get('tag') or '').strip()
        if tag:
            try:
                qs = qs.filter(tags__contains=[tag])
            except Exception:
                qs = qs.none()
        kw = (self.request.query_params.get('search') or '').strip()
        if kw:
            # 全文检索：ngram 解析器按 2 字切分，中文无需分词器
            matched = qs.extra(where=[self.SEARCH_SQL],
                               params=[self._boolean_query(kw)])
            qs = matched if matched.exists() else qs.filter(
                Q(title__icontains=kw) | Q(content_plain__icontains=kw))
        ordering = self.request.query_params.get('ordering') or 'pinned'
        return qs.order_by(*self.ORDERING_MAP.get(ordering, self.ORDERING_MAP['pinned']))

    @staticmethod
    def _boolean_query(kw: str) -> str:
        """把关键词转成 BOOLEAN MODE 短语：多词之间要求全部出现。"""
        tokens = [t for t in re.split(r'\s+', kw) if t]
        return ' +'.join(f'"{t}"' for t in tokens)
    
    # 自定义序列化器，根据操作返回不同的序列化器
    def get_serializer_class(self):
        if self.action=='list':
            return NoteListSerializer
        elif self.action in ['create','update','partial_update']:
            return NoteCreateUpdateSerializer
        return NoteDetailSerializer

    def perform_create(self, serializer):
        # 自动绑定用户
        serializer.save(user=self.request.user)

    def perform_destroy(self, instance):
        """软删除：笔记进回收站，可在回收站恢复。"""
        instance.is_deleted = True
        instance.deleted_at = timezone.now()
        instance.save(update_fields=["is_deleted", "deleted_at"])

#测验视图
    @action(detail=False, methods=['get'], url_path='tags')
    def tags(self, request):
        """当前用户所有未删除笔记的标签及使用次数。"""
        counter = {}
        for tags in Note.objects.filter(user=request.user).values_list('tags', flat=True):
            for tag in tags or []:
                if isinstance(tag, str) and tag:
                    counter[tag] = counter.get(tag, 0) + 1
        data = [{'name': k, 'count': v} for k, v in sorted(
            counter.items(), key=lambda kv: (-kv[1], kv[0]))]
        return Response({'tags': data})

    def _own_notes(self, request):
        ids = request.data.get('ids')
        if not isinstance(ids, list) or not ids:
            return None, Response({'detail': '请选择要操作的笔记'}, status=status.HTTP_400_BAD_REQUEST)
        if not all(isinstance(i, int) for i in ids):
            return None, Response({'detail': 'ids 必须是整数数组'}, status=status.HTTP_400_BAD_REQUEST)
        notes = list(Note.objects.filter(user=request.user, id__in=ids))
        if not notes:
            return None, Response({'detail': '没有找到可操作的笔记'}, status=status.HTTP_400_BAD_REQUEST)
        return notes, None

    @action(detail=False, methods=['post'], url_path='bulk-delete')
    def bulk_delete(self, request):
        notes, err = self._own_notes(request)
        if err:
            return err
        now = timezone.now()
        Note.objects.filter(id__in=[n.id for n in notes]).update(is_deleted=True, deleted_at=now)
        return Response({'deleted': len(notes)})

    @action(detail=False, methods=['post'], url_path='bulk-move')
    def bulk_move(self, request):
        notes, err = self._own_notes(request)
        if err:
            return err
        notebook_id = request.data.get('notebook')
        notebook = Notebook.objects.filter(id=notebook_id, user=request.user).first()
        if notebook is None:
            return Response({'detail': '无效的笔记本'}, status=status.HTTP_400_BAD_REQUEST)
        Note.objects.filter(id__in=[n.id for n in notes]).update(notebook=notebook)
        return Response({'updated': len(notes)})

    @action(detail=False, methods=['post'], url_path='bulk-tag')
    def bulk_tag(self, request):
        notes, err = self._own_notes(request)
        if err:
            return err
        try:
            add_tags = normalize_tags(request.data.get('tags') or [])
        except Exception as exc:
            detail = getattr(exc, 'detail', ['标签格式不正确'])
            return Response({'detail': detail[0] if isinstance(detail, list) else detail},
                            status=status.HTTP_400_BAD_REQUEST)
        if not add_tags:
            return Response({'detail': '请输入要添加的标签'}, status=status.HTTP_400_BAD_REQUEST)
        updated = 0
        for note in notes:
            merged = list(note.tags or [])
            seen = {t.lower() for t in merged if isinstance(t, str)}
            for tag in add_tags:
                if tag.lower() not in seen and len(merged) < MAX_TAGS:
                    merged.append(tag)
                    seen.add(tag.lower())
            if merged != (note.tags or []):
                note.tags = merged
                note.save(update_fields=['tags', 'updated_at'])
                updated += 1
        return Response({'updated': updated})

    @action(detail=False, methods=['post'], url_path='upload-image')
    def upload_image(self, request):
        """上传 Markdown 笔记内嵌图片，返回可访问 URL。"""
        image = request.FILES.get('image')
        if image is None:
            return Response({'detail': '未收到图片'}, status=status.HTTP_400_BAD_REQUEST)
        if image.size > 5 * 1024 * 1024:
            return Response({'detail': '图片不能超过 5MB'}, status=status.HTTP_400_BAD_REQUEST)
        ext = os.path.splitext(image.name or '')[1].lower()
        if ext not in {'.png', '.jpg', '.jpeg', '.gif', '.webp'}:
            return Response({'detail': '仅支持 png/jpg/jpeg/gif/webp 图片'}, status=status.HTTP_400_BAD_REQUEST)
        name = default_storage.save(f'note_images/{uuid.uuid4().hex}{ext}', image)
        return Response({'url': f'{settings.MEDIA_URL}{name}'}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='versions')
    def versions(self, request, pk=None):
        note = self.get_object()
        data = NoteVersionSerializer(note.versions.all()[:20], many=True).data
        return Response({'versions': data})

    @action(detail=True, methods=['post'], url_path=r'versions/(?P<version_id>\d+)/restore')
    def restore_version(self, request, pk=None, version_id=None):
        note = self.get_object()
        version = NoteVersion.objects.filter(id=version_id, note=note, user=request.user).first()
        if version is None:
            return Response({'detail': '历史版本不存在'}, status=status.HTTP_404_NOT_FOUND)
        # 先把当前内容存成版本，再恢复，便于反悔
        NoteVersion.objects.create(
            note=note, user=note.user, title=note.title, content_md=note.content_md,
            content_plain=note.content_plain, tags=note.tags or [],
        )
        note.title = version.title
        note.content_md = version.content_md
        note.content_plain = version.content_plain
        note.tags = version.tags or []
        note.save(update_fields=['title', 'content_md', 'content_plain', 'tags', 'updated_at'])
        return Response({'detail': '已恢复到该版本', 'note': NoteDetailSerializer(note).data})

class QuizViewSet(viewsets.GenericViewSet):
    serializer_class = QuizStatusSerializer  # 设置默认序列化器，避免错误
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        """获取用户的所有测验列表（含答题统计）"""
        quizzes = (
            Quiz.objects.filter(user=request.user)
            # 笔记进回收站后，其测验不再出现在列表（练习卷无笔记，保留）
            .filter(Q(note__isnull=True) | Q(note__is_deleted=False))
            .select_related('note')
            .prefetch_related('attempts')
            .order_by('-created_at')
        )

        data = []
        for q in quizzes:
            attempts = list(q.attempts.all())  # 已被 prefetch，不再逐条查库
            # 未作答的临时练习卷不进入答题历史，避免反复「再练一组」冲淡正式测验记录
            # 按 is_practice 判定：绑定了 note 的自适应练习卷同样属于临时练习卷
            if q.is_practice and not attempts:
                continue
            q._attempt_count = len(attempts)
            q._best_score = max((a.score for a in attempts), default=0)
            q._last_attempt_at = attempts[0].completed_at if attempts else None
            data.append(QuizListSerializer(q).data)
        return Response(data)

    # 生成测验接口（支持幂等：同一 Idempotency-Key 的重复请求只生成一个测验）
    @action(detail=False, methods=['post'], url_path='generate/(?P<note_id>\\d+)',throttle_classes=[GenerateQuizRateThrottle])
    def generate(self, request, note_id=None):
        # 校验笔记是否存在且属于当前用户
        try:
            note = Note.objects.get(id=note_id, user=request.user)
        except Note.DoesNotExist:
            return Response({'detail': '笔记不存在'}, status=status.HTTP_404_NOT_FOUND)
        # 校验输入参数
        serializer = GenerateQuizSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        question_count = serializer.validated_data['question_count']
        question_types = serializer.validated_data.get('question_types') or ['single']
        #检查笔记内容是否足够长
        if not note.content_plain or len(note.content_plain) < 50:
            return Response(
                {'detail': '笔记内容太短，至少需要50个字符才能生成测验'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # ===== 幂等处理 =====
        # 前端每次"生成"会带一个唯一编号 Idempotency-Key；相同编号的重复请求
        # （手滑连点、网络重试）不会重复创建测验，而是返回已有测验。
        idem_key = (request.headers.get('Idempotency-Key') or '')[:160]
        idem_cache_key = f'idem:quiz:{request.user.id}:{idem_key}' if idem_key else None

        if idem_key:
            existing = _find_idempotent_quiz(request.user, idem_key, idem_cache_key)
            if existing is not None:
                return Response({
                    'quiz_id': existing.id,
                    'status': existing.status,
                    'message': '检测到重复请求，返回已有测验',
                    'duplicated': True,
                }, status=status.HTTP_202_ACCEPTED)

        # ===== 同一笔记并发去重 =====
        # 该笔记已有活跃的生成任务（心跳未过期）时直接复用，避免重复消耗大模型配额。
        # 超过 QUIZ_STUCK_MINUTES 未心跳的旧任务视为卡死，不阻断新任务，交给看门狗回收。
        stuck_threshold = timezone.now() - timedelta(minutes=settings.QUIZ_STUCK_MINUTES)
        active = (
            Quiz.objects.filter(user=request.user, note=note, status='processing')
            .filter(Q(heartbeat_at__gte=stuck_threshold)
                    | Q(heartbeat_at__isnull=True, created_at__gte=stuck_threshold))
            .order_by('-created_at')
            .first()
        )
        if active is not None:
            return Response({
                'quiz_id': active.id,
                'status': active.status,
                'message': '该笔记已有生成任务，正在继续跟踪进度',
                'reused': True,
            }, status=status.HTTP_202_ACCEPTED)

        # 创建 Quiz 记录
        try:
            quiz = Quiz.objects.create(
                note=note,
                user=request.user,
                question_count=question_count,
                question_types=question_types,
                question_type_plan=serializer.validated_data.get('question_type_plan') or [],
                status='processing',
                idempotency_key=idem_key or None,
            )
        except IntegrityError:
            # 并发兜底：唯一约束 (user, idempotency_key) 拦下了重复创建
            existing = Quiz.objects.filter(user=request.user, idempotency_key=idem_key).first()
            if existing is not None:
                if idem_cache_key:
                    cache.set(idem_cache_key, existing.id, 86400)
                return Response({
                    'quiz_id': existing.id,
                    'status': existing.status,
                    'message': '检测到重复请求，返回已有测验',
                    'duplicated': True,
                }, status=status.HTTP_202_ACCEPTED)
            raise

        if idem_cache_key:
            cache.set(idem_cache_key, quiz.id, 86400)   # 缓存 24 小时，便于快速判重

        # 生成追踪 ID，用于关联 Django → Celery → FastAPI 调用链
        trace_id = str(uuid.uuid4())[:8]

        # 提交异步任务
        task = generate_quiz.delay(quiz.id, trace_id=trace_id)
        quiz.celery_task_id = task.id
        quiz.save(update_fields=['celery_task_id'])

        return Response({
            'quiz_id': quiz.id,
            'status': 'processing',
            'message': '测验正在生成中，请稍候...'
        }, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get'], url_path='status')
    def status(self, request, pk=None):
        """查询测验生成状态"""
        try:
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)

        serializer = QuizStatusSerializer(quiz)
        return Response(serializer.data)

    @action(detail=True, methods=['post'], url_path='stream-ticket', throttle_classes=[StreamTicketRateThrottle])
    def stream_ticket(self, request, pk=None):
        """签发一次性 SSE 票据（60 秒内有效，使用后立即作废），避免 JWT 出现在 URL 与日志。"""
        try:
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)
        ticket = secrets.token_urlsafe(24)
        cache.set(f'sse:ticket:{ticket}', {'user_id': request.user.pk, 'quiz_id': quiz.id}, 60)
        return Response({'ticket': ticket, 'expires_in': 60})

    @action(detail=True, methods=['post'], url_path='cancel-delete')
    def cancel_delete(self, request, pk=None):
        """取消并删除生成中的测验"""
        try:
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)

        if quiz.status != 'processing':
            return Response({'detail': '只能取消生成中的测验'}, status=status.HTTP_400_BAD_REQUEST)

        # 撤销 Celery 异步任务
        if quiz.celery_task_id:
            try:
                from config.celery import app
                app.control.revoke(quiz.celery_task_id, terminate=False)
            except Exception:
                pass

        # 级联删除测验及其所有关联数据（题目、答题记录、错题）
        quiz.delete()

        return Response({'status': 'deleted', 'message': '已取消并删除测验'})

    @action(detail=True, methods=['post'], url_path='delete')
    def delete_quiz(self, request, pk=None):
        """删除测验（支持已完成和生成失败的测验）"""
        try:
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)

        # 如果是生成中的测验，尝试撤销 Celery 任务
        if quiz.celery_task_id:
            try:
                from config.celery import app
                app.control.revoke(quiz.celery_task_id, terminate=False)
            except Exception:
                pass

        # 级联删除测验及其所有关联数据（题目、答题记录、错题）
        quiz.delete()

        return Response({'status': 'deleted', 'message': '已删除测验'})

    @action(detail=True, methods=['post'], url_path='retry',
            throttle_classes=[GenerateQuizRateThrottle])
    def retry(self, request, pk=None):
        """重试生成失败的测验：复用原记录，重新投递出题任务。"""
        try:
            quiz = Quiz.objects.select_related('note').get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)

        if quiz.status != 'failed':
            return Response({'detail': '只有生成失败的测验可以重试'},
                            status=status.HTTP_400_BAD_REQUEST)
        note = quiz.note
        if note is None or note.is_deleted:
            return Response({'detail': '原笔记已删除，无法重试，请重新选择笔记生成'},
                            status=status.HTTP_400_BAD_REQUEST)
        if not note.content_plain or len(note.content_plain) < 50:
            return Response({'detail': '笔记内容太短，至少需要50个字符才能生成测验'},
                            status=status.HTTP_400_BAD_REQUEST)

        updated = Quiz.objects.filter(id=quiz.id, status='failed').update(
            status='processing',
            error_message='',
            progress={'stage': 'analyzing', 'done': 0, 'total': 1,
                      'message': '已重新提交任务，等待处理…'},
            heartbeat_at=timezone.now(),
        )
        if not updated:
            return Response({'detail': '测验状态已变化，请刷新后重试'},
                            status=status.HTTP_409_CONFLICT)

        replayed = mark_failed_tasks_replayed(quiz.id)
        trace_id = str(uuid.uuid4())[:8]
        task = generate_quiz.delay(quiz.id, trace_id=trace_id)
        Quiz.objects.filter(id=quiz.id).update(celery_task_id=task.id)
        return Response({
            'quiz_id': quiz.id,
            'status': 'processing',
            'message': '已重新提交生成任务',
            'replayed_tasks': replayed,
        }, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get'], url_path='manage-questions')
    def manage_questions(self, request, pk=None):
        """题目管理用：返回含答案与解析的题目列表（仅测验所有者可见）。"""
        try:
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)
        serializer = QuestionWithAnswerSerializer(quiz.questions.all(), many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'questions/(?P<question_id>\d+)')
    def question_detail(self, request, pk=None, question_id=None):
        """单题操作：PATCH 手工修正题目，DELETE 删除题目（AI 出题错误时不必删整卷）。"""
        quiz = Quiz.objects.filter(id=pk, user=request.user).first()
        if quiz is None:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)
        question = quiz.questions.filter(id=question_id).first()
        if question is None:
            return Response({'detail': '题目不存在'}, status=status.HTTP_404_NOT_FOUND)

        if request.method == 'DELETE':
            if quiz.questions.count() <= 1:
                return Response({'detail': '至少保留一道题目，不能删除最后一题'},
                                status=status.HTTP_400_BAD_REQUEST)
            with transaction.atomic():
                question.delete()
                remaining = quiz.questions.count()
                Quiz.objects.filter(id=quiz.id).update(question_count=remaining)
            return Response({'status': 'deleted', 'question_count': remaining})

        serializer = QuestionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        merged = {
            'stem': question.stem,
            'options': question.options,
            'answer': question.answer,
            'explanation': question.explanation or '',
            'question_type': question.question_type,
        }
        merged.update(serializer.validated_data)
        try:
            cleaned = validate_question_payload(merged)
        except ValidationError as exc:
            return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
        for field, value in cleaned.items():
            setattr(question, field, value)
        question.save(update_fields=list(cleaned.keys()))
        return Response(QuestionWithAnswerSerializer(question).data)


    @action(detail=False, methods=['post'], url_path='adaptive',
            throttle_classes=[AdaptiveQuizRateThrottle])
    def adaptive(self, request):
        """自适应组卷：按知识点掌握度选题，复制成一次练习。

        支持 Idempotency-Key：同一键的重复请求（连点、网络重试）只创建一份练习卷。
        """
        from .adaptive import select_adaptive_questions, FOCUS_PRESETS, covered_kp_details

        note_id = request.data.get('note_id')
        notebook_id = request.data.get('notebook_id')
        focus = request.data.get('focus') or 'balanced'
        if focus not in FOCUS_PRESETS:
            return Response({'detail': '不支持的练习侧重（balanced/weak/wrong）'},
                            status=status.HTTP_400_BAD_REQUEST)
        raw_types = request.data.get('question_types')
        question_types = None
        if raw_types:
            allowed_types = {'single', 'multiple', 'true_false'}
            if (not isinstance(raw_types, list)
                    or not set(raw_types).issubset(allowed_types)):
                return Response(
                    {'detail': 'question_types（题型列表）仅支持 single / multiple / true_false'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            question_types = list(dict.fromkeys(raw_types))
        # 严格校验题量：非法值或越界直接 400，不再静默回退 5 或截断
        raw_count = request.data.get('count', 5)
        if isinstance(raw_count, bool):
            count = None
        elif isinstance(raw_count, int):
            count = raw_count
        elif isinstance(raw_count, str) and raw_count.strip().lstrip('-').isdigit():
            count = int(raw_count.strip())
        else:
            count = None
        if count is None or not 1 <= count <= 20:
            return Response(
                {'detail': 'count（题量）须为 1—20 的整数'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        note = None
        notebook = None
        if note_id:
            note = Note.objects.filter(id=note_id, user=request.user).first()
            if note is None:
                return Response({'detail': '笔记不存在'}, status=status.HTTP_404_NOT_FOUND)
        if notebook_id:
            notebook = Notebook.objects.filter(id=notebook_id, user=request.user).first()
            if notebook is None:
                return Response({'detail': '笔记本不存在'}, status=status.HTTP_404_NOT_FOUND)
        if note is not None and notebook is not None and note.notebook_id != notebook.id:
            return Response(
                {'detail': '所选笔记不属于指定笔记本，请调整练习范围'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 幂等键与正式出题共用 Quiz.idempotency_key 唯一约束
        idem_key = (request.headers.get('Idempotency-Key') or '')[:160]
        idem_cache_key = f'idem:adaptive:{request.user.id}:{idem_key}' if idem_key else None
        if idem_key:
            existing = _find_idempotent_quiz(request.user, idem_key, idem_cache_key)
            if existing is not None:
                return Response(
                    self._adaptive_payload(existing, note, notebook, focus=focus,
                                       question_types=question_types, duplicated=True),
                    status=status.HTTP_200_OK,
                )

        selected, covered = select_adaptive_questions(
            request.user, note=note, notebook=notebook, count=count,
            focus=focus, question_types=question_types,
        )
        if not selected:
            return Response(
                {'detail': '暂无可用于自适应练习的题目，请先生成测验'},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            with transaction.atomic():
                temp_quiz = _create_practice_quiz(
                    request.user, note=note, question_count=len(selected),
                    idempotency_key=idem_key or None,
                )
                new_questions = []
                for q in selected:
                    # 练习卷打乱选项顺序，并同步重映射解析中的选项字母，削弱背答案
                    options, answer, explanation = shuffle_question_options(
                        q.options, q.answer, q.explanation, question_type=q.question_type
                    )
                    new_q = Question.objects.create(
                        quiz=temp_quiz,
                        stem=q.stem,
                        options=options,
                        answer=answer,
                        explanation=explanation,
                        question_type=q.question_type,
                        origin_id=q.origin_id or q.id,
                    )
                    for link in q.kp_links.all():
                        QuestionKnowledgePoint.objects.get_or_create(question=new_q, kp=link.kp)
                    new_questions.append(new_q)
        except IntegrityError:
            existing = _find_idempotent_quiz(request.user, idem_key, idem_cache_key)
            if existing is not None:
                return Response(
                    self._adaptive_payload(existing, note, notebook, focus=focus,
                                       question_types=question_types, duplicated=True),
                    status=status.HTTP_200_OK,
                )
            raise

        serializer = QuestionWithAnswerSerializer(new_questions, many=True)
        preset = FOCUS_PRESETS[focus]
        selection = []
        for src, new_q in zip(selected, new_questions):
            detail = dict(getattr(src, '_adaptive_selection', {}))
            detail['question_id'] = new_q.id
            detail['stem'] = new_q.stem
            selection.append(detail)
        covered_kps = covered_kp_details(request.user, covered)
        insufficient = len(new_questions) < count
        warnings = []
        if insufficient:
            warnings.append(
                f'当前范围仅有 {len(new_questions)} 道可用题，已按实际题量组卷（请求 {count} 题）'
            )
        strategy = {
            'focus': focus,
            'focus_label': preset['label'],
            'target': preset['target'],
            'coverage_weight': preset['coverage_weight'],
            'wrong_bonus': preset['wrong_bonus'],
            'question_types': question_types or [],
        }
        # 策略留痕：把本次策略、覆盖知识点与逐题选题分写入练习卷，供追溯与幂等回放
        trace = {
            **strategy,
            'requested_count': count,
            'actual_count': len(new_questions),
            'insufficient': insufficient,
            'covered_kp_ids': sorted(covered),
            'covered_kps': covered_kps,
            'selection': selection,
        }
        temp_quiz.adaptive_strategy = trace
        temp_quiz.save(update_fields=['adaptive_strategy'])
        return Response({
            'practice_quiz_id': temp_quiz.id,
            'count': len(new_questions),
            'requested_count': count,
            'insufficient': insufficient,
            'warnings': warnings,
            'covered_kp_ids': sorted(covered),
            'covered_kps': covered_kps,
            'note_id': note.id if note else None,
            'notebook_id': notebook.id if notebook else None,
            'focus': focus,
            'question_types': question_types or [],
            'strategy': strategy,
            'selection': selection,
            'questions': serializer.data,
        }, status=status.HTTP_200_OK)

    def _adaptive_payload(self, quiz, note=None, notebook=None, focus='balanced',
                          question_types=None, duplicated=False):
        """自适应组卷幂等命中时的响应，优先回放首次组卷的留痕策略与选题依据。"""
        from .adaptive import FOCUS_PRESETS, covered_kp_details
        questions = list(quiz.questions.all().prefetch_related('kp_links'))
        trace = quiz.adaptive_strategy or {}
        preset = FOCUS_PRESETS.get(trace.get('focus', focus), FOCUS_PRESETS['balanced'])
        covered = trace.get('covered_kp_ids')
        if covered is None:
            covered = sorted({link.kp_id for q in questions for link in q.kp_links.all()})
        covered_kps = trace.get('covered_kps') or covered_kp_details(quiz.user, covered)
        requested_count = trace.get('requested_count') or len(questions)
        insufficient = trace.get('insufficient', len(questions) < requested_count)
        warnings = []
        if insufficient:
            warnings.append(
                f'当前范围仅有 {len(questions)} 道可用题，已按实际题量组卷（请求 {requested_count} 题）'
            )
        strategy = {
            'focus': trace.get('focus', focus),
            'focus_label': preset['label'],
            'target': trace.get('target', preset['target']),
            'coverage_weight': trace.get('coverage_weight', preset['coverage_weight']),
            'wrong_bonus': trace.get('wrong_bonus', preset['wrong_bonus']),
            'question_types': trace.get('question_types', question_types or []),
        }
        payload = {
            'practice_quiz_id': quiz.id,
            'count': len(questions),
            'requested_count': requested_count,
            'insufficient': insufficient,
            'warnings': warnings,
            'covered_kp_ids': sorted(covered),
            'covered_kps': covered_kps,
            'note_id': note.id if note else None,
            'notebook_id': notebook.id if notebook else None,
            'focus': strategy['focus'],
            'question_types': strategy['question_types'],
            'strategy': strategy,
            'selection': trace.get('selection') or [],
            'questions': QuestionWithAnswerSerializer(questions, many=True).data,
        }
        if duplicated:
            payload['duplicated'] = True
        return payload

    @action(detail=True, methods=['get'], url_path='adaptive-strategy')
    def adaptive_strategy_detail(self, request, pk=None):
        """GET /api/v1/quizzes/<id>/adaptive-strategy/ —— 追溯自适应组卷策略与选题依据。"""
        try:
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)
        trace = quiz.adaptive_strategy or {}
        if not trace:
            return Response(
                {'detail': '该测验没有自适应组卷留痕'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response({'quiz_id': quiz.id, 'is_practice': quiz.is_practice, **trace})


    @action(detail=True, methods=['get'], url_path='questions')
    def questions(self, request, pk=None):
        """获取测验的所有题目（答题用，不返回答案）"""
        try:
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)

        if quiz.status != 'completed':
            return Response({'detail': '测验尚未生成完毕'}, status=status.HTTP_400_BAD_REQUEST)

        questions = quiz.questions.all()
        serializer = QuestionSerializer(questions, many=True)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'], url_path='attempt')
    def attempt(self, request, pk=None):
        # 幂等键：Redis 缓存 + 数据库唯一约束双重防重复提交
        idem_key = (request.headers.get('Idempotency-Key') or '')[:128] or None
        cache_key = f'attempt:{request.user.id}:{pk}:{idem_key}' if idem_key else None
        if cache_key:
            cached = cache.get(cache_key)
            if cached:
                return Response(cached, status=status.HTTP_200_OK)

        # 校验输入答案参数是否符合要求
        serializer = SubmitAnswerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        answers = serializer.validated_data['answers']
        duration_seconds = serializer.validated_data.get('duration_seconds', 0)
        seen_ids = set()
        for item in answers:
            if item['question_id'] in seen_ids:
                return Response({'detail': '提交的题目ID存在重复'}, status=status.HTTP_400_BAD_REQUEST)
            seen_ids.add(item['question_id'])

        score = 0
        total = 0
        answers_detail = []
        try:
            with transaction.atomic():
                # 行锁：同一测验的并发提交串行化，避免重复计分与重复 BKT/SM-2 更新
                quiz = Quiz.objects.select_for_update().filter(id=pk, user=request.user).first()
                if quiz is None:
                    return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)
                if quiz.status != 'completed':
                    return Response({'detail': '测验尚未生成完毕'}, status=status.HTTP_400_BAD_REQUEST)

                if idem_key:
                    existing = QuizAttempt.objects.filter(
                        user=request.user, quiz=quiz, idempotency_key=idem_key
                    ).first()
                    if existing:
                        return Response(_existing_attempt_payload(existing), status=status.HTTP_200_OK)

                questions = list(
                    Question.objects.filter(quiz=quiz)
                    .select_related('origin')
                    .prefetch_related('kp_links__kp')
                )
                question_map = {q.id: q for q in questions}
                submitted_ids = {a['question_id'] for a in answers}
                if not submitted_ids.issubset(question_map.keys()):
                    return Response({'detail': '提交的题目ID包含不存在的题目'}, status=status.HTTP_400_BAD_REQUEST)

                # 未提交的题目按空作答补齐：分数、BKT、SM-2、错题本口径保持一致
                if len(submitted_ids) < len(questions):
                    answers = list(answers) + [
                        {'question_id': qid, 'selected': ''}
                        for qid in sorted(question_map.keys() - submitted_ids)
                    ]

                # 学习画像统一折算到原始题（origin）：练习卷副本不单独建知识点/错题记录
                canonical_ids = {q.origin_id or q.id for q in questions}
                canonical_map = {
                    c.id: c for c in Question.objects.filter(id__in=canonical_ids)
                    .prefetch_related('kp_links__kp')
                }
                canonical_kp_ids = {
                    link.kp_id
                    for c in canonical_map.values()
                    for link in c.kp_links.all()
                }
                # 按主键升序预锁本次涉及的掌握度与排程行：固定并发加锁顺序避免死锁，
                # 并保证紧随其后的「答题前掌握度快照」读到串行化之后的值
                if connection.vendor == 'mysql':
                    list(
                        UserKPMastery.objects.select_for_update()
                        .filter(user=request.user, kp_id__in=sorted(canonical_kp_ids))
                        .order_by('id')
                    )
                    list(
                        ReviewSchedule.objects.select_for_update()
                        .filter(user=request.user, question_id__in=sorted(canonical_ids))
                        .order_by('id')
                    )
                # 答题前掌握度快照：SM-2 必须读本次作答前的 p，不能用 BKT 更新后的值
                mastery_before = dict(
                    UserKPMastery.objects.filter(
                        user=request.user, kp_id__in=canonical_kp_ids
                    ).values_list('kp_id', 'p_mastery')
                )

                for answer_item in answers:
                    qid = answer_item['question_id']
                    selected = answer_item['selected']
                    question = question_map[qid]
                    canonical = canonical_map.get(question.origin_id or question.id) or question
                    correct = question.answer
                    is_right = grade_answer(question.question_type, correct, selected)
                    error_type = diagnose_answer(question.question_type, correct, selected)
                    # SM-2 质量分按错因分三档：全对 4、多选无错选漏选 2、其余错答 1
                    # （q<3 均重置间隔，仅 EF 降幅不同，不改变 BKT 二元观测口径）
                    if is_right:
                        sm2_quality = 4
                    elif question.question_type == 'multiple' and error_type in ('missing', 'extra'):
                        sm2_quality = 2
                    else:
                        sm2_quality = 1

                    # BKT / SM-2 / 错题本均按原始题更新，保证重练与自适应练习有效
                    for link in canonical.kp_links.all():
                        update_mastery(
                            request.user, link.kp, is_right,
                            question_type=question.question_type,
                        )
                    update_review_schedule(
                        request.user, canonical, is_right,
                        mastery_before=mastery_before,
                        quality=sm2_quality,
                    )

                    # 练习卷/复习卷打乱过选项：把副本所选字母映射回原题字母，
                    # 保证错题本按原题选项高亮「你的答案」时不错位
                    letter_map = inverse_option_letter_map(
                        canonical.options, question.options
                    )
                    canonical_selected = normalize_answer(
                        "".join(
                            letter_map.get(ch.upper(), ch.upper())
                            for ch in (selected or "")
                        )
                    )

                    if is_right:
                        # 重练答对自动消解错题
                        WrongQuestion.objects.filter(user=request.user, question=canonical).delete()
                    else:
                        wrong_q, created = WrongQuestion.objects.get_or_create(
                            user=request.user,
                            question=canonical,
                            defaults={
                                'quiz': canonical.quiz,
                                'user_answer': canonical_selected,
                                'wrong_count': 1,
                            },
                        )
                        if not created:
                            wrong_q.wrong_count += 1
                            wrong_q.user_answer = canonical_selected
                            wrong_q.quiz = canonical.quiz
                            wrong_q.save()

                    if is_right:
                        score += 1
                    answers_detail.append({
                        'question_id': qid,
                        'stem': question.stem,
                        'options': question.options,
                        'selected': selected,
                        'correct': correct,
                        'is_right': is_right,
                        'error_type': error_type,
                        'partial_score': partial_score(question.question_type, correct, selected),
                        'explanation': question.explanation,
                        'question_type': question.question_type,
                    })

                total = len(questions)
                correct_rate = score / total if total > 0 else 0.0
                breakdown = build_breakdown(answers_detail)
                # 本次作答引起的掌握度变化（无历史记录时以默认初始掌握度 0.30 为基线）
                mastery_after = dict(
                    UserKPMastery.objects.filter(
                        user=request.user, kp_id__in=canonical_kp_ids
                    ).values_list('kp_id', 'p_mastery')
                )
                kp_names = dict(
                    KnowledgePoint.objects.filter(id__in=canonical_kp_ids)
                    .values_list('id', 'name')
                )
                mastery_changes = []
                for kp_id, after in mastery_after.items():
                    before = mastery_before.get(kp_id, 0.30)
                    delta = round(after - before, 4)
                    if abs(delta) >= 0.0001:
                        mastery_changes.append({
                            'kp_id': kp_id,
                            'kp_name': kp_names.get(kp_id, ''),
                            'before': round(before, 4),
                            'after': round(after, 4),
                            'delta': delta,
                        })
                mastery_changes.sort(key=lambda x: abs(x['delta']), reverse=True)

                attempt_record = QuizAttempt.objects.create(
                    quiz=quiz,
                    user=request.user,
                    score=score,
                    total=total,
                    correct_rate=round(correct_rate, 2),
                    answers_detail=answers_detail,
                    breakdown=breakdown,
                    mastery_changes=mastery_changes,
                    duration_seconds=duration_seconds,
                    idempotency_key=idem_key,
                )
        except IntegrityError:
            # 并发下命中数据库唯一约束：返回已落库的首次结果
            existing = QuizAttempt.objects.filter(
                user=request.user, quiz_id=pk, idempotency_key=idem_key
            ).first()
            if existing is None:
                raise
            return Response(_existing_attempt_payload(existing), status=status.HTTP_200_OK)

        payload = {
            'attempt_id': attempt_record.id,
            'score': score,
            'total': total,
            'correct_rate': round(correct_rate, 2),
            'answers_detail': answers_detail,
            'breakdown': breakdown,
            'mastery_changes': mastery_changes,
            'duration_seconds': duration_seconds,
        }
        if cache_key:
            cache.set(cache_key, payload, 86400)
        return Response(payload, status=status.HTTP_200_OK)

    

    #获取所有答题记录
    @action(detail=True, methods=['get'], url_path='attempts')
    def attempts(self, request, pk=None):

        try:    
            quiz = Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)

        qs = QuizAttempt.objects.filter(quiz=quiz, user=request.user).order_by('-completed_at', '-id')
        paginator = NotePagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        if page is not None:
            return paginator.get_paginated_response(QuizAttemptSerializer(page, many=True).data)
        return Response(QuizAttemptSerializer(qs, many=True).data)
    
     #测验回顾
    @action(detail=True, methods=['get'], url_path='review')
    def review(self, request, pk=None):
        try:
            quiz=Quiz.objects.get(id=pk, user=request.user)
        except Quiz.DoesNotExist:
            return Response({'detail': '测验不存在'}, status=status.HTTP_404_NOT_FOUND)
        
        if quiz.status!='completed':
            return Response({'detail': '测验未完成'}, status=status.HTTP_400_BAD_REQUEST)
        #获取题目数据
        questions=quiz.questions.all()
        question_data=QuestionWithAnswerSerializer(questions, many=True).data

        #最近一次答题记录
        last_attempt=QuizAttempt.objects.filter(quiz=quiz,user=request.user).order_by('-completed_at').first()
        attempt_data=QuizAttemptSerializer(last_attempt).data if last_attempt else None

        return Response({
            'quiz_id': quiz.id,
            'note_title': quiz.note.title if quiz.note_id else '自适应练习卷',
            'question_count': quiz.question_count,
            'questions': question_data,
            'last_attempt': attempt_data
        })
    
#错题视图
class WrongQuestionViewSet(viewsets.GenericViewSet):
    serializer_class = WrongQuestionSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = NotePagination

    #获取错题列表（排除所属笔记或笔记本已移入回收站的错题）
    def get_queryset(self):
        return (
            WrongQuestion.objects.filter(
                user=self.request.user,
                quiz__note__is_deleted=False,
                quiz__note__notebook__is_deleted=False,
            )
            .select_related('question', 'quiz', 'quiz__note', 'quiz__note__notebook')
            .prefetch_related(
                'question__kp_links__kp',
                Prefetch(
                    'question__review_schedules',
                    queryset=ReviewSchedule.objects.filter(user=self.request.user),
                    to_attr='user_reviews',
                ),
            )
        )

    @staticmethod
    def _apply_filters(queryset, params):
        """统一应用测验/笔记本/标签筛选；非法整型参数抛 ValidationError。"""
        quiz_id = params.get('quiz_id')
        if quiz_id:
            try:
                queryset = queryset.filter(quiz_id=int(quiz_id))
            except (TypeError, ValueError):
                raise ValidationError({'quiz_id': '测验 ID 须为整数'})
        notebook_id = params.get('notebook_id')
        if notebook_id:
            try:
                queryset = queryset.filter(quiz__note__notebook_id=int(notebook_id))
            except (TypeError, ValueError):
                raise ValidationError({'notebook_id': '笔记本 ID 须为整数'})
        tag = params.get('tag')
        if tag:
            queryset = queryset.filter(quiz__note__tags__contains=[tag])
        return queryset

    @staticmethod
    def _stats(queryset):
        """按当前筛选条件返回全量统计，不受分页影响。"""
        return {
            'total': queryset.count(),
            'quiz_count': queryset.values('quiz_id').distinct().count(),
            'notebook_count': queryset.filter(
                quiz__note__notebook_id__isnull=False
            ).values('quiz__note__notebook_id').distinct().count(),
            'max_wrong_count': queryset.aggregate(m=Max('wrong_count'))['m'] or 0,
        }

    def _quiz_options(self):
        """全量错题涉及的测验选项，供前端筛选下拉使用。"""
        rows = (
            self.get_queryset()
            .values('quiz_id', 'quiz__note__title')
            .distinct()
            .order_by('quiz_id')
        )
        return [
            {'id': r['quiz_id'], 'note_title': r['quiz__note__title'] or ''}
            for r in rows
        ]

    #获取当前用户错题
    @action(detail=False, methods=['get'], url_path='list')
    def wrong_list(self, request):
        try:
            queryset = self._apply_filters(self.get_queryset(), request.query_params)
        except ValidationError as exc:
            return Response({'detail': '筛选参数格式不正确', 'errors': exc.detail},
                            status=status.HTTP_400_BAD_REQUEST)
        allowed_orderings = ('-last_wrong_at', '-wrong_count', '-wrong_count,-last_wrong_at')
        ordering = request.query_params.get('ordering', '-last_wrong_at')
        if ordering not in allowed_orderings:
            ordering = '-last_wrong_at'
        queryset = queryset.order_by(ordering, 'question_id')
        stats = self._stats(queryset)
        quiz_options = self._quiz_options()

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            response = self.get_paginated_response(serializer.data)
            response.data['stats'] = stats
            response.data['quiz_options'] = quiz_options
            return response

        serializer = self.get_serializer(queryset, many=True)
        return Response({
            'results': serializer.data,
            'stats': stats,
            'quiz_options': quiz_options,
        })
    
    #错题重练接口
    @action(detail=False, methods=['post'], url_path='re-practice')
    def re_practice(self, request):
        raw_count = request.data.get('limit', 5)
        if isinstance(raw_count, bool):
            return Response({'detail': 'limit（题目数量）须为 1—50 的整数'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            limit = int(raw_count)
        except (TypeError, ValueError):
            return Response({'detail': 'limit（题目数量）须为 1—50 的整数'},
                            status=status.HTTP_400_BAD_REQUEST)
        if not 1 <= limit <= 50:
            return Response({'detail': 'limit（题目数量）须为 1—50 的整数'},
                            status=status.HTTP_400_BAD_REQUEST)

        idem_key = (request.headers.get('Idempotency-Key') or '')[:160]
        idem_cache_key = f'idem:wrong:{request.user.id}:{idem_key}' if idem_key else None
        if idem_key:
            existing = _find_idempotent_quiz(request.user, idem_key, idem_cache_key)
            if existing is not None and existing.is_practice:
                return Response(self._practice_payload(existing, duplicated=True),
                                status=status.HTTP_200_OK)

        try:
            queryset = self._apply_filters(self.get_queryset(), request.data)
        except ValidationError as exc:
            return Response({'detail': '筛选参数格式不正确', 'errors': exc.detail},
                            status=status.HTTP_400_BAD_REQUEST)

        # 按错误次数、最近错误时间优先，再按题目去重，保持高频错题在前
        question_ids = []
        seen = set()
        for wq in queryset.order_by('-wrong_count', '-last_wrong_at', 'question_id'):
            if wq.question_id not in seen:
                seen.add(wq.question_id)
                question_ids.append(wq.question_id)
                if len(question_ids) >= limit:
                    break
        if not question_ids:
            return Response({'detail': '错题本为空'}, status=status.HTTP_404_NOT_FOUND)

        try:
            with transaction.atomic():
                temp_quiz = _create_practice_quiz(
                    request.user, question_count=len(question_ids),
                    idempotency_key=idem_key or None,
                )
                original_questions = {
                    q.id: q for q in Question.objects.filter(id__in=question_ids)
                    .prefetch_related('kp_links__kp')
                }
                new_questions = []
                for qid in question_ids:
                    q = original_questions.get(qid)
                    if q is None:
                        continue
                    options, answer, explanation = shuffle_question_options(
                        q.options, q.answer, q.explanation, question_type=q.question_type
                    )
                    new_q = Question.objects.create(
                        stem=q.stem,
                        options=options,
                        answer=answer,
                        explanation=explanation,
                        question_type=q.question_type,
                        quiz=temp_quiz,
                        origin_id=q.origin_id or q.id,
                    )
                    for link in q.kp_links.all():
                        QuestionKnowledgePoint.objects.get_or_create(question=new_q, kp=link.kp)
                    new_questions.append(new_q)
        except IntegrityError:
            existing = Quiz.objects.filter(
                user=request.user, idempotency_key=idem_key, is_practice=True
            ).first()
            if existing is None:
                raise
            return Response(self._practice_payload(existing, duplicated=True),
                            status=status.HTTP_200_OK)

        if idem_cache_key:
            cache.set(idem_cache_key, temp_quiz.id, 86400)
        return Response(self._practice_payload(temp_quiz, questions=new_questions),
                        status=status.HTTP_200_OK)

    @staticmethod
    def _practice_payload(quiz, questions=None, duplicated=False):
        if questions is None:
            questions = list(quiz.questions.all().prefetch_related('kp_links'))
        payload = {
            'practice_quiz_id': quiz.id,
            'questions': QuestionWithAnswerSerializer(questions, many=True).data,
        }
        if duplicated:
            payload['duplicated'] = True
        return payload
    
    #获取所有错题关联的标签
    @action(detail=False, methods=['get'], url_path='tags')
    def tags(self, request):
        queryset = self.get_queryset().filter(quiz__note__tags__isnull=False)
        tag_set = set()
        for wq in queryset:
            tags = wq.quiz.note.tags
            if isinstance(tags, list):
                for t in tags:
                    if isinstance(t, str) and t.strip():
                        tag_set.add(t.strip())
        return Response({'tags': sorted(tag_set)})

    #错题移除接口：默认仅移除错题记录，drop_schedule=true 时一并取消该题复习排程
    @action(detail=True, methods=['delete'], url_path='remove')
    def remove(self, request, pk=None):
        try:
            wrong_q = WrongQuestion.objects.get(id=pk, user=request.user)
        except WrongQuestion.DoesNotExist:
            return Response({'detail': '错题不存在'}, status=status.HTTP_404_NOT_FOUND)
        drop_schedule = request.query_params.get('drop_schedule') in ('1', 'true', 'True')
        if drop_schedule:
            canonical = wrong_q.question.origin or wrong_q.question
            ReviewSchedule.objects.filter(user=request.user, question=canonical).delete()
        wrong_q.delete()
        return Response(
            {'detail': '错题已移除', 'schedule_dropped': drop_schedule},
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='bulk-remove')
    def bulk_remove(self, request):
        ids = request.data.get('ids')
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
            return Response({'detail': 'ids 须为 1—100 条的错题 ID 数组'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            ids = [int(i) for i in ids]
        except (TypeError, ValueError):
            return Response({'detail': 'ids 须为整数数组'},
                            status=status.HTTP_400_BAD_REQUEST)
        drop_schedule = bool(request.data.get('drop_schedule', False))
        queryset = WrongQuestion.objects.filter(user=request.user, id__in=ids)
        if drop_schedule:
            pairs = list(queryset.values_list('question_id', 'question__origin_id'))
            canonical_ids = {origin or qid for qid, origin in pairs}
            ReviewSchedule.objects.filter(
                user=request.user, question_id__in=canonical_ids
            ).delete()
        removed, _ = queryset.delete()
        return Response({'removed': removed, 'schedule_dropped': drop_schedule})


MASTERY_SCOPE_NOTE = (
    '作答次数按原题折算，包含正式测验、自适应练习卷与复习卷；'
    '知识点掌握度与样本量置信度均由累计作答次数决定。'
)


class MasteryView(APIView):
    """GET /api/v1/learning/mastery/ —— 掌握度与样本置信度；支持可选分页。

    不传 page/page_size 时返回全量（供学习分析页图表与筛选使用）；
    传入任一分页参数时按 page/page_size 分页并返回 total_pages 等元信息。
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        qs = (
            UserKPMastery.objects.filter(user=request.user)
            .filter(Q(kp__notebook__isnull=True) | Q(kp__notebook__is_deleted=False))
            .select_related('kp', 'kp__notebook')
            .order_by('-p_mastery', 'kp_id')
        )
        raw_page = request.query_params.get('page')
        raw_size = request.query_params.get('page_size')
        paginated = raw_page is not None or raw_size is not None
        page, page_size = 1, 100
        if paginated:
            try:
                page = int(raw_page) if raw_page not in (None, '') else 1
                page_size = int(raw_size) if raw_size not in (None, '') else 100
            except (TypeError, ValueError):
                return Response(
                    {'detail': 'page/page_size 须为正整数，page_size 上限 100'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if page < 1 or not 1 <= page_size <= 100:
                return Response(
                    {'detail': 'page/page_size 须为正整数，page_size 上限 100'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            total = qs.count()
            rows = qs[(page - 1) * page_size: page * page_size]
        else:
            total = None
            rows = qs

        data = {
            'scope_note': MASTERY_SCOPE_NOTE,
            'mastery': [
                {
                    'kp_id': row.kp_id,
                    'kp_name': row.kp.name,
                    'p_mastery': round(row.p_mastery, 4),
                    'accuracy': round(row.correct / row.attempts, 4) if row.attempts else 0.0,
                    'attempts': row.attempts,
                    'correct': row.correct,
                    'confidence': mastery_confidence(row.attempts),
                    'confidence_label': confidence_label(row.attempts),
                    'p_init': row.p_init,
                    'p_transit': row.p_transit,
                    'p_slip': row.p_slip,
                    'p_guess': row.p_guess,
                    'updated_at': row.updated_at.isoformat(),
                    'notebook_id': row.kp.notebook_id,
                    'notebook_name': row.kp.notebook.name if row.kp.notebook_id else '',
                }
                for row in rows
            ]
        }
        if paginated:
            data.update({
                'count': total,
                'page': page,
                'page_size': page_size,
                'total_pages': (total + page_size - 1) // page_size,
            })
        return Response(data)


class LearningOverviewView(APIView):
    """GET /api/v1/learning/overview/ —— 学习分析总览指标。"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        now = timezone.now()
        mastery_rows = list(
            UserKPMastery.objects.filter(user=request.user)
            .filter(Q(kp__notebook__isnull=True) | Q(kp__notebook__is_deleted=False))
            .values_list('p_mastery', 'attempts', 'correct')
        )
        formal = QuizAttempt.objects.filter(user=request.user, quiz__is_practice=False)
        totals = formal.aggregate(answers=Sum('total'), correct=Sum('score'))
        total_answers = totals['answers'] or 0
        total_correct = totals['correct'] or 0
        avg_rate = (total_correct / total_answers) if total_answers else 0.0
        return Response({
            'total_quizzes': formal.count(),
            'total_answers': total_answers,
            'total_correct': total_correct,
            'avg_correct_rate': round(avg_rate, 4),
            'avg_correct_rate_pct': round(avg_rate * 100, 1),
            'total_kps': len(mastery_rows),
            'mastered_kps': sum(1 for p, a, _ in mastery_rows if p >= 0.8 and a >= 5),
            'weak_kps': sum(1 for p, _, _ in mastery_rows if p < 0.5),
            'low_confidence_kps': sum(1 for _, a, _ in mastery_rows if a < 5),
            'due_count': _active_review_schedules(request.user, now).count(),
            'scope_note': (
                '测验数与平均正确率仅统计正式测验；知识点数与掌握度统计排除回收站笔记本，'
                '作答次数按原题折算并含练习卷与复习卷。'
            ),
        })


class LearningCurveView(APIView):
    """GET /api/v1/learning/curve/ —— 正确率曲线，支持时间范围/笔记本筛选与趋势。"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        include_practice = request.query_params.get('include_practice') in ('1', 'true', 'True')
        raw_days = request.query_params.get('days', 'all')
        if raw_days in ('', 'all', 'All', 'ALL'):
            days = None
        elif str(raw_days).isdigit() and 1 <= int(raw_days) <= 3650:
            days = int(raw_days)
        else:
            return Response(
                {'detail': 'days（时间范围）须为 all 或 1—3650 的整数'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        raw_nb = request.query_params.get('notebook_id')
        notebook_id = None
        if raw_nb not in (None, ''):
            if not str(raw_nb).isdigit():
                return Response(
                    {'detail': 'notebook_id（笔记本 ID）须为正整数'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            notebook_id = int(raw_nb)

        qs = QuizAttempt.objects.filter(user=request.user).select_related('quiz', 'quiz__note')
        if not include_practice:
            qs = qs.filter(quiz__is_practice=False)
        if days is not None:
            qs = qs.filter(completed_at__gte=timezone.now() - timedelta(days=days))
        if notebook_id is not None:
            qs = qs.filter(quiz__note__notebook_id=notebook_id)
        rows = list(qs.order_by('-completed_at', '-id')[:100])
        rows.reverse()

        mid = len(rows) // 2
        first_avg = (sum(r.correct_rate for r in rows[:mid]) / mid) if mid else 0.0
        second_avg = (sum(r.correct_rate for r in rows[mid:]) / (len(rows) - mid)) if len(rows) > mid else 0.0
        delta_pp = round((second_avg - first_avg) * 100, 1) if len(rows) >= 2 else 0.0
        direction = 'up' if delta_pp > 0.5 else ('down' if delta_pp < -0.5 else 'flat')
        scope_note = (
            '仅统计正式测验' if not include_practice else '含正式测验、自适应练习卷与复习卷'
        )
        if days is not None:
            scope_note += f'，近 {days} 天'
        if notebook_id is not None:
            scope_note += f'，限定笔记本 #{notebook_id}'
        scope_note += '；趋势为后半段均正确率减前半段均正确率（百分点）。'
        return Response({
            'include_practice': include_practice,
            'days': days if days is not None else 'all',
            'notebook_id': notebook_id,
            'count': len(rows),
            'scope_note': scope_note,
            'trend': {
                'first_avg_pct': round(first_avg * 100, 1),
                'second_avg_pct': round(second_avg * 100, 1),
                'delta_pct_points': delta_pp,
                'direction': direction,
            },
            'curve': [
                {
                    'index': i + 1,
                    'correct_rate': round(row.correct_rate, 4),
                    'correct_rate_pct': round(row.correct_rate * 100, 1),
                    'score': row.score,
                    'total': row.total,
                    'completed_at': row.completed_at.isoformat(),
                    'quiz_type': 'practice' if row.quiz.is_practice else 'formal',
                    'note_title': row.quiz.note.title if row.quiz.note_id else '',
                }
                for i, row in enumerate(rows)
            ]
        })


class ReviewDueView(APIView):
    """GET /api/v1/learning/review/due/ —— 今日到期复习题（单条 SQL 返回总数与前 50 条）。"""
    permission_classes = [permissions.IsAuthenticated]
    ITEM_LIMIT = 50

    @staticmethod
    def _scope(user, now, notebook_id=None):
        qs = _active_review_schedules(user, now)
        if notebook_id:
            try:
                qs = qs.filter(question__quiz__note__notebook_id=int(notebook_id))
            except (TypeError, ValueError):
                raise ValidationError({'notebook_id': 'notebook_id（笔记本 ID）须为整数'})
        return qs

    def get(self, request):
        now = timezone.now()
        try:
            qs = self._scope(request.user, now, request.query_params.get('notebook_id'))
        except ValidationError:
            return Response({'detail': 'notebook_id（笔记本 ID）须为整数'},
                            status=status.HTTP_400_BAD_REQUEST)
        # 窗口函数随行返回到期总数，避免 items 切片后再发一次 count 查询；
        # 遗忘次数优先、到期时间次之，id 兜底保证同条件顺序稳定。
        rows = list(
            qs.select_related(
                'kp', 'question', 'question__quiz__note', 'question__quiz__note__notebook'
            )
            .prefetch_related('question__kp_links__kp')
            .annotate(total_due=Window(expression=Count('id')))
            .order_by('-lapses', 'due_at', 'id')[:self.ITEM_LIMIT]
        )
        items = [
            {
                'schedule_id': r.id,
                'question_id': r.question_id,
                'stem': r.question.stem,
                'due_at': r.due_at.isoformat(),
                'interval_days': r.interval_days,
                'repetitions': r.repetitions,
                'lapses': r.lapses,
                'ease_factor': round(r.ease_factor, 2),
                'question_type': r.question.question_type,
                'kp_name': self._primary_kp_name(r),
                'note_title': r.question.quiz.note.title if r.question.quiz.note_id else '',
                'notebook_id': (
                    r.question.quiz.note.notebook_id if r.question.quiz.note_id else None
                ),
                'notebook_name': (
                    r.question.quiz.note.notebook.name
                    if r.question.quiz.note_id and r.question.quiz.note.notebook_id else ''
                ),
            }
            for r in rows
        ]
        due_count = rows[0].total_due if rows else 0
        return Response({
            'due_count': due_count,
            'returned_count': len(items),
            'has_more': due_count > len(items),
            'items': items,
        })

    @staticmethod
    def _primary_kp_name(row):
        if row.kp_id and row.kp:
            return row.kp.name
        links = list(row.question.kp_links.all())
        if links:
            top = max(links, key=lambda link: (link.weight, link.id))
            return top.kp.name
        return ''


class ReviewPracticeView(APIView):
    """POST /api/v1/learning/review/practice/ —— 用到期题目生成一次复习卷。"""
    permission_classes = [permissions.IsAuthenticated]
    REVIEW_KEY_PREFIX = 'review:'

    def post(self, request):
        now = timezone.now()
        raw_count = request.data.get('count', 10)
        if isinstance(raw_count, bool):
            return Response(
                {'detail': 'count（题目数量）须为 1—50 的整数'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            limit = int(raw_count)
        except (TypeError, ValueError):
            return Response(
                {'detail': 'count（题目数量）须为 1—50 的整数'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not 1 <= limit <= 50:
            return Response(
                {'detail': 'count（题目数量）须为 1—50 的整数'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        notebook_id = None
        if request.data.get('notebook_id'):
            try:
                notebook_id = int(request.data['notebook_id'])
            except (TypeError, ValueError):
                return Response({'detail': 'notebook_id（笔记本 ID）须为整数'},
                                status=status.HTTP_400_BAD_REQUEST)

        # 幂等键与正式出题、自适应组卷共用 Quiz.idempotency_key 唯一约束
        # 复习卷统一加 review: 前缀，便于识别并恢复未作答的复习卷
        raw_key = (request.headers.get('Idempotency-Key') or '')[:130]
        idem_key = f'{self.REVIEW_KEY_PREFIX}{raw_key or uuid.uuid4().hex}'
        idem_cache_key = f'idem:review:{request.user.id}:{idem_key}' if raw_key else None
        if raw_key:
            existing = _find_idempotent_quiz(request.user, idem_key, idem_cache_key)
            if existing is not None and existing.is_practice:
                return Response(
                    self._review_payload(existing, duplicated=True),
                    status=status.HTTP_200_OK,
                )

        # 未作答复习卷保护：同一筛选语境下直接恢复，避免连点生成多份堆叠
        pending_qs = (
            Quiz.objects.filter(
                user=request.user, is_practice=True,
                idempotency_key__startswith=self.REVIEW_KEY_PREFIX,
            )
            .filter(~Exists(QuizAttempt.objects.filter(quiz_id=OuterRef('pk'))))
        )
        if notebook_id is not None:
            pending_qs = pending_qs.filter(
                questions__quiz__note__notebook_id=notebook_id
            ).distinct()
        pending = pending_qs.order_by('-created_at').first()
        if pending is not None:
            return Response(
                self._review_payload(pending, duplicated=True, resumed=True),
                status=status.HTTP_200_OK,
            )

        try:
            qs = ReviewDueView._scope(request.user, now, notebook_id)
        except ValidationError:
            return Response({'detail': 'notebook_id（笔记本 ID）须为整数'},
                            status=status.HTTP_400_BAD_REQUEST)
        rows = list(
            qs.select_related('question')
            .order_by('-lapses', 'due_at', 'id')[:limit]
        )
        if not rows:
            return Response({'detail': '今日没有需要复习的题目'}, status=status.HTTP_404_NOT_FOUND)

        try:
            with transaction.atomic():
                temp_quiz = _create_practice_quiz(
                    request.user, question_count=len(rows),
                    idempotency_key=idem_key,
                )
                new_questions = []
                for row in rows:
                    q = row.question
                    # 复习卷同样打乱选项并同步重映射解析字母，避免背答案
                    options, answer, explanation = shuffle_question_options(
                        q.options, q.answer, q.explanation, question_type=q.question_type
                    )
                    new_q = Question.objects.create(
                        quiz=temp_quiz,
                        stem=q.stem,
                        options=options,
                        answer=answer,
                        explanation=explanation,
                        question_type=q.question_type,
                        origin_id=q.origin_id or q.id,
                    )
                    for link in q.kp_links.all():
                        QuestionKnowledgePoint.objects.get_or_create(question=new_q, kp=link.kp)
                    new_questions.append(new_q)
        except IntegrityError:
            existing = Quiz.objects.filter(
                user=request.user, idempotency_key=idem_key, is_practice=True
            ).first()
            if existing is None:
                raise
            return Response(
                self._review_payload(existing, duplicated=True),
                status=status.HTTP_200_OK,
            )

        if idem_cache_key:
            cache.set(idem_cache_key, temp_quiz.id, 86400)
        return Response(
            self._review_payload(temp_quiz, questions=new_questions),
            status=status.HTTP_200_OK,
        )

    @staticmethod
    def _review_payload(quiz, questions=None, duplicated=False, resumed=False):
        if questions is None:
            questions = list(quiz.questions.all().prefetch_related('kp_links'))
        payload = {
            'practice_quiz_id': quiz.id,
            'count': len(questions),
            'questions': QuestionWithAnswerSerializer(questions, many=True).data,
        }
        if duplicated:
            payload['duplicated'] = True
        if resumed:
            payload['resumed'] = True
        return payload


class ImportNotesView(APIView):
    """POST /api/v1/io/import/ —— 导入 Markdown/TXT 文件为笔记。"""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        files = request.FILES.getlist('files')
        if not files:
            return Response({'detail': '未收到文件'}, status=status.HTTP_400_BAD_REQUEST)
        if len(files) > 20:
            return Response({'detail': '一次最多导入 20 个文件'}, status=status.HTTP_400_BAD_REQUEST)
        for f in files:
            if f.size > 2 * 1024 * 1024:
                return Response({'detail': f'文件「{f.name}」超过 2MB 上限'},
                                status=status.HTTP_400_BAD_REQUEST)

        notebook_id = request.data.get('notebook_id')
        with transaction.atomic():
            if notebook_id not in (None, ''):
                try:
                    nb_pk = int(notebook_id)
                except (TypeError, ValueError):
                    return Response(
                        {'detail': '目标笔记本不存在或无权访问'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                notebook = Notebook.objects.filter(pk=nb_pk, user=request.user).first()
                if notebook is None:
                    return Response(
                        {'detail': '目标笔记本不存在或无权访问'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            else:
                notebook = _get_or_create_default_import_notebook(request.user)

            existing_titles = set(
                Note.objects.filter(user=request.user, notebook=notebook).values_list('title', flat=True)
            )
            created, skipped, renamed = 0, 0, 0
            skipped_reasons = []
            for f in files:
                name = f.name or ''
                if not name.lower().endswith(('.md', '.markdown', '.txt')):
                    skipped += 1
                    skipped_reasons.append({'name': name, 'reason': '仅支持 .md/.markdown/.txt'})
                    continue
                raw = self._decode_text(f.read())
                if not raw.strip():
                    skipped += 1
                    skipped_reasons.append({'name': name, 'reason': '文件内容为空'})
                    continue
                base_title = os.path.splitext(os.path.basename(name))[0][:255] or '导入笔记'
                title = base_title
                counter = 2
                while title in existing_titles:
                    suffix = f' ({counter})'
                    title = base_title[:255 - len(suffix)] + suffix
                    counter += 1
                if title != base_title:
                    renamed += 1
                existing_titles.add(title)
                Note.objects.create(
                    title=title,
                    content_md=raw,
                    content_plain=md_to_plain_text(raw),
                    notebook=notebook,
                    user=request.user,
                )
                created += 1

        return Response({
            'created': created,
            'skipped': skipped,
            'renamed': renamed,
            'skipped_reasons': skipped_reasons,
            'notebook_id': notebook.id,
            'notebook_name': notebook.name,
        })


    @staticmethod
    def _decode_text(data: bytes) -> str:
        """优先 UTF-8（含 BOM），失败回退 GB18030（兼容 GBK/GB2312 的 Windows 文本）。"""
        for encoding in ('utf-8-sig', 'gb18030'):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return data.decode('utf-8', errors='ignore')


class ExportQuestionsView(APIView):
    """GET /api/v1/io/export/ —— 导出当前用户正式测验的题目为 CSV。

    练习卷、错题重练卷与复习卷都是正式题的打乱副本（origin 指向原题），
    不应混入题库备份；已移入回收站的笔记/笔记本关联题目也一并排除。
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        questions = (
            Question.objects.filter(
                quiz__user=request.user,
                quiz__status='completed',
                quiz__is_practice=False,
            )
            .filter(
                Q(quiz__note__isnull=True)
                | Q(quiz__note__is_deleted=False, quiz__note__notebook__is_deleted=False)
            )
            .select_related('quiz', 'quiz__note', 'quiz__note__notebook')
            .prefetch_related('kp_links__kp')
            .order_by('quiz_id', 'id')
        )
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')  # UTF-8 BOM，Excel 打开不乱码
        response['Content-Disposition'] = 'attachment; filename="quizforge_questions.csv"'

        rows = list(questions)
        max_options = max([len(q.options or []) for q in rows] + [4])
        option_headers = [
            f'选项{chr(65 + i)}' if i < 26 else f'选项{i + 1}'
            for i in range(max_options)
        ]
        writer = csv.writer(response)
        writer.writerow([
            _csv_safe_cell(h) for h in (
                ['题型', '题干'] + option_headers
                + ['答案', '解析', '知识点', '题目ID', '测验ID', '笔记', '笔记本', '原题ID']
            )
        ])
        for q in rows:
            options = list(q.options or []) + [''] * max_options
            kps = '、'.join(link.kp.name for link in q.kp_links.all())
            note = q.quiz.note
            values = (
                [q.get_question_type_display(), q.stem]
                + options[:max_options]
                + [q.answer, q.explanation or '', kps,
                   q.id, q.quiz_id,
                   note.title if note else '',
                   note.notebook.name if note and note.notebook_id else '',
                   q.origin_id or '']
            )
            writer.writerow([_csv_safe_cell(v) for v in values])
        return response


def _safe_zip_segment(text, fallback):
    """清理 ZIP 路径中的非法字符，控制长度，并保留可读性。"""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', str(text or '')).strip()
    return cleaned[:80] or fallback


class ExportNotesView(APIView):
    """GET /api/v1/io/export-notes/ —— 按笔记本目录导出 Markdown ZIP 备份（含清单与历史版本）。"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        notes = list(
            Note.objects.filter(user=request.user, notebook__is_deleted=False)
            .select_related('notebook')
            .order_by('notebook_id', 'id')
        )
        versions = list(
            NoteVersion.objects.filter(user=request.user, note__in=notes)
            .select_related('note', 'note__notebook')
            .order_by('note_id', 'created_at', 'id')
        )
        buf = io.BytesIO()
        used = set()
        dirs = {}
        manifest_notes = []
        manifest_versions = []
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for note in notes:
                nb = note.notebook
                nb_dir = dirs.setdefault(
                    nb.id,
                    f'{_safe_zip_segment(nb.name, "笔记本")}_{nb.id}',
                )
                stem = _safe_zip_segment(note.title, f'note_{note.id}')
                filename = f'{nb_dir}/{stem}.md'
                n = 2
                while filename in used:
                    filename = f'{nb_dir}/{stem} ({n}).md'
                    n += 1
                used.add(filename)
                zf.writestr(filename, note.content_md or '')
                manifest_notes.append({
                    'path': filename, 'id': note.id, 'title': note.title,
                    'notebook': nb.name, 'tags': note.tags,
                    'created_at': note.created_at.isoformat(),
                    'updated_at': note.updated_at.isoformat(),
                })
            for v in versions:
                nb = v.note.notebook
                nb_dir = dirs[nb.id]
                stem = _safe_zip_segment(v.title, f'version_{v.id}')
                filename = f'{nb_dir}/_versions/{stem}__v{v.id}.md'
                n = 2
                while filename in used:
                    filename = f'{nb_dir}/_versions/{stem}__v{v.id}_{n}.md'
                    n += 1
                used.add(filename)
                zf.writestr(filename, v.content_md or '')
                manifest_versions.append({
                    'path': filename, 'id': v.id, 'note_id': v.note_id,
                    'title': v.title, 'tags': v.tags,
                    'created_at': v.created_at.isoformat(),
                })
            nb_by_id = {note.notebook.id: note.notebook for note in notes}
            manifest = {
                'export_version': 2,
                'exported_at': timezone.now().isoformat(),
                'notebooks': [
                    {'id': nb_id, 'name': nb_by_id[nb_id].name, 'path': nb_dir}
                    for nb_id, nb_dir in dirs.items()
                ],
                'notes': manifest_notes,
                'note_versions': manifest_versions,
            }
            zf.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        buf.seek(0)
        response = HttpResponse(buf.getvalue(), content_type='application/zip')
        response['Content-Disposition'] = 'attachment; filename="quizforge_notes.zip"'
        return response


# ===== 回收站 =====

def _restore_trash_object(user, kind, obj):
    """恢复单条回收站记录，返回 (是否成功, 说明)。"""
    if kind == 'notebooks':
        if Notebook.objects.filter(user=user, name=obj.name).exists():
            return False, '已存在同名笔记本，请先重命名或删除后再恢复。'
        # 与该笔记本同批删除的笔记一并恢复（按删除时间戳匹配）
        Note.all_objects.filter(
            notebook=obj, is_deleted=True, deleted_at=obj.deleted_at
        ).update(is_deleted=False, deleted_at=None)
    else:
        parent = Notebook.all_objects.filter(pk=obj.notebook_id).first()
        if parent is not None and parent.is_deleted:
            return False, '所属笔记本仍在回收站，请先恢复该笔记本。'
    obj.is_deleted = False
    obj.deleted_at = None
    obj.save(update_fields=['is_deleted', 'deleted_at'])
    return True, '已恢复'


class TrashView(APIView):
    """GET /api/v1/trash/ —— 回收站内容（支持 q 搜索与可选分页）。"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        q = (request.query_params.get('q') or '').strip()
        kind = request.query_params.get('kind') or ''
        if kind and kind not in ('notebooks', 'notes'):
            return Response({'detail': 'kind 须为 notebooks 或 notes'}, status=status.HTTP_400_BAD_REQUEST)
        page_raw = request.query_params.get('page')
        size_raw = request.query_params.get('page_size')
        paged = page_raw is not None or size_raw is not None
        page, size = 1, 50
        if paged:
            try:
                page = int(page_raw or 1)
                size = int(size_raw or 50)
            except (TypeError, ValueError):
                return Response({'detail': 'page/page_size 须为整数'}, status=status.HTTP_400_BAD_REQUEST)
            if page < 1 or not 1 <= size <= 100:
                return Response({'detail': 'page 须 ≥1，page_size 须为 1—100'},
                                status=status.HTTP_400_BAD_REQUEST)

        nb_qs = Notebook.all_objects.filter(user=request.user, is_deleted=True).order_by('-deleted_at', '-id')
        if q:
            nb_qs = nb_qs.filter(name__icontains=q)
        note_qs = (Note.all_objects.filter(user=request.user, is_deleted=True)
                   .select_related('notebook').order_by('-deleted_at', '-id'))
        if q:
            note_qs = note_qs.filter(title__icontains=q)
        if kind == 'notebooks':
            note_qs = note_qs.none()
        elif kind == 'notes':
            nb_qs = nb_qs.none()

        notebooks = list(nb_qs)
        notes = list(note_qs)
        # 恢复笔记本时只还原 deleted_at 与其一致的笔记（同批删除）。
        # 按笔记本统计「同批可恢复」与「此前单独删除」两类数量，避免列表数字
        # 与实际恢复结果不一致。
        deleted_times = {}
        if notebooks:
            for nb_id, deleted_at in (
                Note.all_objects
                .filter(user=request.user, is_deleted=True, notebook_id__in=[nb.id for nb in notebooks])
                .values_list('notebook_id', 'deleted_at')
            ):
                deleted_times.setdefault(nb_id, []).append(deleted_at)
        nb_items = [{
            'id': nb.id,
            'name': nb.name,
            'note_count': sum(1 for t in deleted_times.get(nb.id, []) if t == nb.deleted_at),
            'detached_note_count': sum(1 for t in deleted_times.get(nb.id, []) if t != nb.deleted_at),
            'deleted_at': nb.deleted_at,
        } for nb in notebooks]
        note_items = [{
            'id': n.id,
            'title': n.title,
            'notebook_id': n.notebook_id,
            'notebook_name': n.notebook.name if n.notebook_id else '',
            'deleted_at': n.deleted_at,
        } for n in notes]

        response_data = {'notebooks': nb_items, 'notes': note_items}
        if paged:
            source = nb_items if kind == 'notebooks' else note_items if kind == 'notes' else nb_items + note_items
            total = len(source)
            start = (page - 1) * size
            sliced = source[start:start + size]
            response_data['count'] = total
            response_data['page'] = page
            response_data['page_size'] = size
            response_data['total_pages'] = (total + size - 1) // size
            if kind == 'notebooks':
                response_data['notebooks'] = sliced
            elif kind == 'notes':
                response_data['notes'] = sliced
            else:
                # 混合列表按类型拆回原有字段，保持前端结构兼容
                response_data['notebooks'] = [x for x in sliced if 'note_count' in x]
                response_data['notes'] = [x for x in sliced if 'note_count' not in x]
        return Response(response_data)


class TrashItemView(APIView):
    """POST /api/v1/trash/{kind}/{pk}/ 恢复；DELETE 彻底删除。

    kind 取 notebooks 或 notes；恢复按用户隔离校验。
    """
    permission_classes = [permissions.IsAuthenticated]
    MODELS = {'notebooks': Notebook, 'notes': Note}

    def _get(self, request, kind, pk):
        model = self.MODELS.get(kind)
        if model is None:
            raise Http404('无效的回收站类型')
        obj = model.all_objects.filter(pk=pk, user=request.user, is_deleted=True).first()
        if obj is None:
            raise Http404('回收站中没有该记录')
        return obj

    def post(self, request, kind, pk):
        obj = self._get(request, kind, pk)
        ok, message = _restore_trash_object(request.user, kind, obj)
        if not ok:
            return Response({'detail': message}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'detail': message})

    def delete(self, request, kind, pk):
        obj = self._get(request, kind, pk)
        obj.delete()  # 彻底删除：级联清理其笔记/测验/题目/答题等
        return Response(status=status.HTTP_204_NO_CONTENT)


class TrashBatchView(APIView):
    """POST /api/v1/trash/batch/ —— 批量恢复或彻底删除回收站记录。"""
    permission_classes = [permissions.IsAuthenticated]
    MODELS = {'notebooks': Notebook, 'notes': Note}

    def post(self, request):
        kind = request.data.get('kind')
        action = request.data.get('action')
        if kind not in self.MODELS or action not in ('restore', 'purge'):
            return Response(
                {'detail': '参数无效：kind 须为 notebooks/notes，action 须为 restore/purge'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ids = request.data.get('ids')
        if not isinstance(ids, list) or not ids or len(ids) > 50:
            return Response({'detail': 'ids 须为 1—50 条记录的数组'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            ids = [int(pk) for pk in dict.fromkeys(ids)]
        except (TypeError, ValueError):
            return Response({'detail': 'ids 须为整数数组'}, status=status.HTTP_400_BAD_REQUEST)

        objs = {
            obj.id: obj
            for obj in self.MODELS[kind].all_objects.filter(
                pk__in=ids, user=request.user, is_deleted=True
            )
        }
        succeeded, failed = [], []
        for pk in ids:
            obj = objs.get(pk)
            if obj is None:
                failed.append({'id': pk, 'reason': '记录不存在或无权限'})
                continue
            if action == 'restore':
                ok, message = _restore_trash_object(request.user, kind, obj)
            else:
                obj.delete()  # 级联清理其笔记/测验/题目/答题等
                ok, message = True, '已彻底删除'
            if ok:
                succeeded.append(pk)
            else:
                failed.append({'id': pk, 'reason': message})
        return Response({'action': action, 'kind': kind, 'succeeded': succeeded, 'failed': failed})


# ===== 全量学习数据导出 =====

class ExportLearningDataView(APIView):
    """GET /api/v1/learning/export/ —— 流式导出当前用户全部学习数据（JSON 下载）。"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user = request.user
        # 与学习分析、错题本、复习调度保持同一回收站口径：笔记或所属笔记本
        # 任一已软删除，其题目、答题、错题、掌握度与复习排程均不进入导出。
        notebooks = Notebook.objects.filter(user=user)
        notes = (Note.objects.filter(user=user, notebook__is_deleted=False)
                 .select_related('notebook'))
        quizzes = (Quiz.objects.filter(user=user)
                   .filter(Q(note__isnull=True)
                           | Q(note__is_deleted=False, note__notebook__is_deleted=False))
                   .select_related('note'))
        questions = (Question.objects.filter(quiz__in=quizzes)
                     .prefetch_related('kp_links__kp'))
        attempts = QuizAttempt.objects.filter(user=user, quiz__in=quizzes)
        wrongs = (WrongQuestion.objects.filter(user=user, quiz__in=quizzes)
                  .select_related('question'))
        kps = (KnowledgePoint.objects.filter(user=user)
               .filter(Q(notebook__isnull=True) | Q(notebook__is_deleted=False))
               .select_related('notebook'))
        mastery = UserKPMastery.objects.filter(user=user, kp__in=kps).select_related('kp')
        reviews = (ReviewSchedule.objects.filter(user=user, question__quiz__in=quizzes)
                   .select_related('kp'))
        versions = (NoteVersion.objects.filter(user=user, note__in=notes)
                    .select_related('note', 'note__notebook'))
        active_kp_ids = set(kps.values_list('id', flat=True))
        exported_at = timezone.now().isoformat()

        sections = {
            'notebooks': [
                {'id': nb.id, 'name': nb.name, 'created_at': nb.created_at}
                for nb in notebooks
            ],
            'notes': [
                {
                    'title': n.title,
                    'notebook': n.notebook.name if n.notebook_id else '',
                    'content_md': n.content_md,
                    'tags': n.tags,
                    'created_at': n.created_at,
                    'updated_at': n.updated_at,
                } for n in notes
            ],
            'note_versions': [
                {
                    'id': v.id,
                    'note_title': v.note.title,
                    'notebook': v.note.notebook.name if v.note.notebook_id else '',
                    'title': v.title,
                    'content_md': v.content_md,
                    'content_plain': v.content_plain,
                    'tags': v.tags,
                    'created_at': v.created_at,
                } for v in versions
            ],
            'knowledge_points': [
                {
                    'name': kp.name,
                    'notebook': kp.notebook.name if kp.notebook_id else '',
                    'description': kp.description,
                } for kp in kps
            ],
            'quizzes': [
                {
                    'id': q.id,
                    'note': q.note.title if q.note_id else '',
                    'status': q.status,
                    'question_count': q.question_count,
                    'is_practice': q.is_practice,
                    'question_types': q.question_types,
                    'question_type_plan': q.question_type_plan,
                    'adaptive_strategy': q.adaptive_strategy,
                    'created_at': q.created_at,
                } for q in quizzes
            ],
            'questions': [
                {
                    'id': q.id,
                    'quiz_id': q.quiz_id,
                    'origin_id': q.origin_id,
                    'stem': q.stem,
                    'options': q.options,
                    'answer': q.answer,
                    'explanation': q.explanation,
                    'question_type': q.question_type,
                    'knowledge_points': [link.kp.name for link in q.kp_links.all()],
                } for q in questions
            ],
            'attempts': [
                {
                    'id': a.id,
                    'quiz_id': a.quiz_id,
                    'score': a.score,
                    'total': a.total,
                    'correct_rate': a.correct_rate,
                    'answers_detail': a.answers_detail,
                    'breakdown': a.breakdown,
                    'mastery_changes': a.mastery_changes,
                    'duration_seconds': a.duration_seconds,
                    'completed_at': a.completed_at.isoformat(),
                } for a in attempts
            ],
            'wrong_questions': [
                {
                    'question_id': w.question_id,
                    'stem': w.question.stem,
                    'user_answer': w.user_answer,
                    'wrong_count': w.wrong_count,
                    'last_wrong_at': w.last_wrong_at.isoformat(),
                } for w in wrongs
            ],
            'mastery': [
                {
                    'kp': m.kp.name,
                    'p_mastery': round(m.p_mastery, 4),
                    'p_init': m.p_init,
                    'p_transit': m.p_transit,
                    'p_slip': m.p_slip,
                    'p_guess': m.p_guess,
                    'attempts': m.attempts,
                    'correct': m.correct,
                    'confidence': mastery_confidence(m.attempts),
                    'confidence_label': confidence_label(m.attempts),
                    'updated_at': m.updated_at.isoformat(),
                } for m in mastery
            ],
            'review_schedule': [
                {
                    'id': r.id,
                    'question_id': r.question_id,
                    'kp': r.kp.name if r.kp_id in active_kp_ids else '',
                    'interval_days': r.interval_days,
                    'ease_factor': round(r.ease_factor, 3),
                    'repetitions': r.repetitions,
                    'lapses': r.lapses,
                    'last_reviewed_at': r.last_reviewed_at.isoformat() if r.last_reviewed_at else None,
                    'due_at': r.due_at.isoformat(),
                } for r in reviews
            ],
        }

        def stream():
            head = {
                'export_version': 3,
                'exported_at': exported_at,
                'user': {'username': user.username, 'email': user.email},
            }
            yield json.dumps(head, ensure_ascii=False, default=str)[:-1] + ',\n'
            items = list(sections.items())
            for idx, (key, value) in enumerate(items):
                chunk = json.dumps({key: value}, ensure_ascii=False, default=str)[1:-1]
                yield chunk + (',\n' if idx < len(items) - 1 else '\n')
            yield '}\n'

        response = StreamingHttpResponse(stream(), content_type='application/json; charset=utf-8')
        filename = f"quizforge-learning-export-{timezone.localtime():%Y%m%d-%H%M}.json"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


def _parse_iso_datetime(value):
    """解析导出 JSON 里的 ISO 时间；无法解析时返回 None。"""
    if not value:
        return None
    try:
        dt = parse_datetime(str(value))
    except (TypeError, ValueError):
        return None
    if dt is not None and timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


class ImportLearningDataView(APIView):
    """POST /api/v1/learning/import/ —— 回灌本系统导出的学习数据 JSON 备份。

    按名称/题干内容去重，可安全重复导入；练习卷副本不回灌，避免题库重复。
    """
    permission_classes = [permissions.IsAuthenticated]
    SECTIONS = (
        'notebooks', 'notes', 'note_versions', 'knowledge_points', 'quizzes',
        'questions', 'attempts', 'wrong_questions', 'mastery', 'review_schedule',
    )

    def post(self, request):
        data = request.data
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                return Response({'detail': '不是合法的 JSON 文本'},
                                status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(data, dict) or data.get('export_version') not in (2, 3):
            return Response(
                {'detail': '仅支持本系统导出的 export_version=2/3 JSON 备份'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        exported_at = str(data.get('exported_at') or '')[:64]
        if not exported_at:
            return Response({'detail': '备份缺少 exported_at 标识'},
                            status=status.HTTP_400_BAD_REQUEST)
        if any(len(data.get(key) or []) > 2000 for key in self.SECTIONS):
            return Response({'detail': '单个数据段超过 2000 条，超出导入上限'},
                            status=status.HTTP_400_BAD_REQUEST)

        user = request.user
        if Quiz.objects.filter(user=user, progress__imported_from=exported_at).exists():
            return Response({'already_imported': True, 'detail': '该备份已导入过'})

        counts = {key: 0 for key in self.SECTIONS}
        skipped_practice_quizzes = 0
        with transaction.atomic():
            type(user).objects.select_for_update().get(pk=user.pk)

            # 1. 笔记本
            nb_map = {}
            max_pos = Notebook.objects.filter(user=user).aggregate(Max('position'))['position__max']
            next_pos = (max_pos if max_pos is not None else -1) + 1
            for item in data.get('notebooks') or []:
                name = str(item.get('name') or '').strip()
                if not name or name in nb_map:
                    continue
                nb = Notebook.objects.filter(user=user, name=name).first()
                if nb is None:
                    nb = Notebook.objects.create(user=user, name=name, position=next_pos)
                    next_pos += 1
                nb_map[name] = nb
                counts['notebooks'] += 1

            # 2. 笔记
            note_map = {}
            for item in data.get('notes') or []:
                nb_name = str(item.get('notebook') or '')
                title = str(item.get('title') or '').strip()
                key = (nb_name, title)
                if not title or key in note_map:
                    continue
                nb = nb_map.get(nb_name)
                if nb is None:
                    continue
                note = Note.objects.filter(user=user, notebook=nb, title=title).first()
                if note is None:
                    content_md = str(item.get('content_md') or '')
                    note = Note.objects.create(
                        user=user, notebook=nb, title=title,
                        content_md=content_md,
                        content_plain=md_to_plain_text(content_md),
                        tags=item.get('tags') if isinstance(item.get('tags'), list) else [],
                    )
                note_map[key] = note
                counts['notes'] += 1

            # 3. 历史版本
            for item in data.get('note_versions') or []:
                note = note_map.get((str(item.get('notebook') or ''), str(item.get('note_title') or '')))
                created_at = _parse_iso_datetime(item.get('created_at'))
                if note is None or created_at is None:
                    continue
                title = str(item.get('title') or note.title)
                if NoteVersion.objects.filter(
                    user=user, note=note, title=title, created_at=created_at
                ).exists():
                    continue
                NoteVersion.objects.create(
                    user=user, note=note, title=title,
                    content_md=str(item.get('content_md') or ''),
                    content_plain=str(item.get('content_plain') or ''),
                    tags=item.get('tags') if isinstance(item.get('tags'), list) else [],
                )
                counts['note_versions'] += 1

            # 4. 知识点
            kp_map = {}
            for item in data.get('knowledge_points') or []:
                name = str(item.get('name') or '').strip()
                if not name or name in kp_map:
                    continue
                nb = nb_map.get(str(item.get('notebook') or ''))
                kp, _ = KnowledgePoint.objects.get_or_create(
                    user=user, notebook=nb, name=name,
                    defaults={'description': str(item.get('description') or '')},
                )
                kp_map[name] = kp
                counts['knowledge_points'] += 1

            # 5. 正式测验（跳过练习卷副本）
            note_by_title = {}
            for (_, title), note in note_map.items():
                note_by_title.setdefault(title, note)
            quiz_map = {}
            for item in data.get('quizzes') or []:
                if item.get('is_practice'):
                    skipped_practice_quizzes += 1
                    continue
                old_id = item.get('id')
                note = note_by_title.get(str(item.get('note') or ''))
                quiz = Quiz.objects.create(
                    user=user, note=note,
                    status=item.get('status') if item.get('status') in ('processing', 'completed', 'failed') else 'completed',
                    question_count=int(item.get('question_count') or 0),
                    is_practice=False,
                    question_types=item.get('question_types') if isinstance(item.get('question_types'), list) else [],
                    question_type_plan=item.get('question_type_plan') if isinstance(item.get('question_type_plan'), list) else [],
                    adaptive_strategy=item.get('adaptive_strategy') if isinstance(item.get('adaptive_strategy'), dict) else {},
                    progress={'imported_from': exported_at},
                )
                quiz_map[old_id] = quiz
                counts['quizzes'] += 1

            # 6. 题目与知识点关联
            question_map = {}
            for item in data.get('questions') or []:
                quiz = quiz_map.get(item.get('quiz_id'))
                if quiz is None:
                    continue
                stem = str(item.get('stem') or '')
                existing = Question.objects.filter(quiz=quiz, stem=stem).first()
                if existing is None:
                    q_type = item.get('question_type')
                    existing = Question.objects.create(
                        quiz=quiz, stem=stem,
                        options=item.get('options') if isinstance(item.get('options'), list) else [],
                        answer=str(item.get('answer') or ''),
                        explanation=str(item.get('explanation') or ''),
                        question_type=q_type if q_type in ('single', 'multiple', 'true_false') else 'single',
                    )
                    counts['questions'] += 1
                for kp_name in item.get('knowledge_points') or []:
                    kp = kp_map.get(kp_name)
                    if kp is None:
                        kp, _ = KnowledgePoint.objects.get_or_create(
                            user=user, notebook=quiz.note.notebook if quiz.note_id else None, name=kp_name
                        )
                        kp_map[kp_name] = kp
                    QuestionKnowledgePoint.objects.get_or_create(question=existing, kp=kp)
                question_map[item.get('id')] = existing

            # 7. 答题记录
            for item in data.get('attempts') or []:
                quiz = quiz_map.get(item.get('quiz_id'))
                if quiz is None:
                    continue
                idem = f'import:{exported_at}:{item.get("id")}'
                if QuizAttempt.objects.filter(user=user, quiz=quiz, idempotency_key=idem).exists():
                    continue
                detail = item.get('answers_detail')
                if isinstance(detail, list):
                    detail = [
                        (
                            {**entry, 'question_id': question_map[entry['question_id']].id}
                            if isinstance(entry, dict) and entry.get('question_id') is not None
                            and entry.get('question_id') in question_map
                            else entry
                        )
                        for entry in detail
                    ]
                else:
                    detail = []
                attempt = QuizAttempt.objects.create(
                    user=user, quiz=quiz,
                    score=int(item.get('score') or 0),
                    total=int(item.get('total') or 0),
                    correct_rate=float(item.get('correct_rate') or 0),
                    answers_detail=detail,
                    breakdown=item.get('breakdown') if isinstance(item.get('breakdown'), dict) else {},
                    mastery_changes=item.get('mastery_changes') if isinstance(item.get('mastery_changes'), list) else [],
                    duration_seconds=int(item.get('duration_seconds') or 0),
                    idempotency_key=idem,
                )
                completed_at = _parse_iso_datetime(item.get('completed_at'))
                if completed_at is not None:
                    QuizAttempt.objects.filter(pk=attempt.pk).update(completed_at=completed_at)
                counts['attempts'] += 1

            # 8. 错题本
            for item in data.get('wrong_questions') or []:
                question = question_map.get(item.get('question_id'))
                if question is None:
                    continue
                wrong, created = WrongQuestion.objects.get_or_create(
                    user=user, question=question,
                    defaults={
                        'quiz': question.quiz,
                        'user_answer': str(item.get('user_answer') or ''),
                        'wrong_count': max(1, int(item.get('wrong_count') or 1)),
                    },
                )
                if created:
                    counts['wrong_questions'] += 1
                last_wrong_at = _parse_iso_datetime(item.get('last_wrong_at'))
                if last_wrong_at is not None:
                    WrongQuestion.objects.filter(pk=wrong.pk).update(last_wrong_at=last_wrong_at)

            # 9. 掌握度
            for item in data.get('mastery') or []:
                kp = kp_map.get(str(item.get('kp') or ''))
                if kp is None:
                    continue
                m, created = UserKPMastery.objects.get_or_create(
                    user=user, kp=kp,
                    defaults={
                        'p_mastery': float(item.get('p_mastery') or 0.30),
                        'p_init': float(item.get('p_init') or 0.30),
                        'p_transit': float(item.get('p_transit') or 0.15),
                        'p_slip': float(item.get('p_slip') or 0.10),
                        'p_guess': float(item.get('p_guess') or 0.25),
                        'attempts': int(item.get('attempts') or 0),
                        'correct': int(item.get('correct') or 0),
                    },
                )
                if created:
                    counts['mastery'] += 1

            # 10. 复习排程
            for item in data.get('review_schedule') or []:
                question = question_map.get(item.get('question_id'))
                due_at = _parse_iso_datetime(item.get('due_at'))
                if question is None or due_at is None:
                    continue
                _, created = ReviewSchedule.objects.get_or_create(
                    user=user, question=question,
                    defaults={
                        'kp': kp_map.get(str(item.get('kp') or '')),
                        'interval_days': int(item.get('interval_days') or 0),
                        'ease_factor': float(item.get('ease_factor') or 2.5),
                        'repetitions': int(item.get('repetitions') or 0),
                        'lapses': int(item.get('lapses') or 0),
                        'last_reviewed_at': _parse_iso_datetime(item.get('last_reviewed_at')),
                        'due_at': due_at,
                    },
                )
                if created:
                    counts['review_schedule'] += 1

        return Response({
            'imported': True,
            'counts': counts,
            'skipped_practice_quizzes': skipped_practice_quizzes,
        })