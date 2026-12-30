"""SM-2 间隔重复调度。"""
import logging
from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from notes.models import ReviewSchedule

logger = logging.getLogger(__name__)

MIN_EF, MAX_EF = 1.3, 2.5


def sm2_next(ease_factor: float, interval_days: int, repetitions: int,
             lapses: int, quality: int):
    """SM-2 核心：返回 (新 EF, 新间隔天数, 新连续答对次数, 新遗忘次数)。

    quality：0-5。答对用 4，答错用 2。
    - EF' = EF + (0.1 - (5-q)(0.08 + (5-q)×0.02))，限制在 [1.3, 2.5]
    - q < 3：重置（间隔 1 天，连续答对清零，遗忘 +1）
    - 否则：间隔 1 → 6 → round(上次间隔 × EF')
    """
    q = max(0, min(5, quality))
    ef = ease_factor + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    ef = max(MIN_EF, min(MAX_EF, ef))

    if q < 3:
        return ef, 1, 0, lapses + 1

    reps = repetitions + 1
    if reps == 1:
        interval = 1
    elif reps == 2:
        interval = 6
    else:
        interval = max(1, round(interval_days * ef))
    return ef, interval, reps, lapses


def mastery_factor_for(user, question, mastery_before=None):
    """取该题关联知识点在「本次答题前」的掌握度均值，作为 SM-2 间隔修正依据。

    优先使用调用方传入的答题前快照，避免 BKT 先更新导致答对后 p 被抬高、
    误触发 1.2 倍间隔放大；多知识点题取均值而非 max，避免高估掌握度。
    返回 None 表示没有可用掌握度，此时保持标准 SM-2 行为。
    """
    try:
        kp_ids = list(question.kp_links.values_list("kp_id", flat=True))
        if not kp_ids:
            return None
        if mastery_before is not None:
            values = [mastery_before[kp_id] for kp_id in kp_ids if kp_id in mastery_before]
        else:
            from notes.models import UserKPMastery
            values = list(
                UserKPMastery.objects.filter(user=user, kp_id__in=kp_ids)
                .values_list("p_mastery", flat=True)
            )
        return sum(values) / len(values) if values else None
    except Exception as e:  # 掌握度读取失败不应阻断答题主流程
        logger.warning("读取掌握度失败，按标准 SM-2 处理: %s", e)
        return None


def update_review_schedule(user, question, is_correct: bool, mastery_before=None, quality=None):
    """答题后更新排程。question 必须是原始题（不是复习卷里的副本）。

    在标准 SM-2 之上叠加掌握度修正：已掌握（≥0.8）且答对时间隔放大 1.2 倍，
    掌握度偏低（<0.4）时间隔缩短 0.7 倍——让记忆调度与知识追踪不各算各的。
    mastery_before 为本次答题前的 {kp_id: p_mastery} 快照。
    quality 为 0—5 的 SM-2 质量分（未传时按答对 4 / 答错 2 推导），
    由答题接口按错因派生；due_at 按本地日期日切到 00:00，避免提交时刻漂移。
    同时把题目主知识点写入 ReviewSchedule.kp，便于按知识点检索到期复习。
    """
    if quality is None:
        quality = 4 if is_correct else 2
    with transaction.atomic():
        # 行锁串行化同一「用户 × 题目」的复习排程更新，防止并发覆盖 EF/间隔/due_at
        obj = (
            ReviewSchedule.objects.select_for_update()
            .filter(user=user, question=question)
            .first()
        )
        if obj is None:
            try:
                with transaction.atomic():
                    obj = ReviewSchedule.objects.create(
                        user=user, question=question, due_at=timezone.now()
                    )
            except IntegrityError:
                obj = ReviewSchedule.objects.select_for_update().get(
                    user=user, question=question
                )

        ef, interval, reps, lapses = sm2_next(
            obj.ease_factor, obj.interval_days, obj.repetitions, obj.lapses, quality
        )

        mastery = mastery_factor_for(user, question, mastery_before)
        if is_correct and mastery is not None:
            if mastery >= 0.8:
                interval = min(365, max(interval, round(interval * 1.2)))
            elif mastery < 0.4:
                interval = max(1, round(interval * 0.7))

        primary_link = question.kp_links.order_by("-weight", "id").first()
        obj.kp_id = primary_link.kp_id if primary_link else None

        now = timezone.now()
        due_date = timezone.localdate(now) + timedelta(days=interval)
        due_at = timezone.make_aware(
            datetime.combine(due_date, time(0, 0)),
            timezone.get_current_timezone(),
        )
        obj.ease_factor = ef
        obj.interval_days = interval
        obj.repetitions = reps
        obj.lapses = lapses
        obj.last_reviewed_at = now
        obj.due_at = due_at
        obj.save(update_fields=[
            "ease_factor", "interval_days", "repetitions",
            "lapses", "kp", "last_reviewed_at", "due_at",
        ])

    logger.info(
        "SM-2 更新 user=%s question=%s correct=%s mastery=%s -> interval=%s due=%s",
        user.id, question.id, is_correct,
        f"{mastery:.2f}" if mastery is not None else "-", interval, obj.due_at,
    )
    return obj
