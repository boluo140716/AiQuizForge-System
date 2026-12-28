"""SM-2 间隔重复调度。"""
import logging
from datetime import timedelta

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


def mastery_factor_for(user, question):
    """取该题关联知识点的最高掌握度，作为 SM-2 间隔修正依据。

    返回 None 表示没有可用掌握度（题目未关联知识点或用户还没作答记录），
    此时保持标准 SM-2 行为。
    """
    try:
        kp_ids = list(question.kp_links.values_list("kp_id", flat=True))
        if not kp_ids:
            return None
        from notes.models import UserKPMastery
        values = list(
            UserKPMastery.objects.filter(user=user, kp_id__in=kp_ids)
            .values_list("p_mastery", flat=True)
        )
        return max(values) if values else None
    except Exception as e:  # 掌握度读取失败不应阻断答题主流程
        logger.warning("读取掌握度失败，按标准 SM-2 处理: %s", e)
        return None


def update_review_schedule(user, question, is_correct: bool):
    """答题后更新排程。question 必须是原始题（不是复习卷里的副本）。

    在标准 SM-2 之上叠加掌握度修正：已掌握（≥0.8）且答对时间隔放大 1.2 倍，
    掌握度偏低（<0.4）时间隔缩短 0.7 倍——让记忆调度与知识追踪不各算各的。
    """
    quality = 4 if is_correct else 2
    obj, _ = ReviewSchedule.objects.get_or_create(
        user=user,
        question=question,
        defaults={"due_at": timezone.now()},
    )
    ef, interval, reps, lapses = sm2_next(
        obj.ease_factor, obj.interval_days, obj.repetitions, obj.lapses, quality
    )

    mastery = mastery_factor_for(user, question)
    if is_correct and mastery is not None:
        if mastery >= 0.8:
            interval = min(365, max(interval, round(interval * 1.2)))
        elif mastery < 0.4:
            interval = max(1, round(interval * 0.7))

    now = timezone.now()
    obj.ease_factor = ef
    obj.interval_days = interval
    obj.repetitions = reps
    obj.lapses = lapses
    obj.last_reviewed_at = now
    obj.due_at = now + timedelta(days=interval)
    obj.save(update_fields=[
        "ease_factor", "interval_days", "repetitions",
        "lapses", "last_reviewed_at", "due_at",
    ])

    logger.info(
        "SM-2 更新 user=%s question=%s correct=%s mastery=%s -> interval=%s due=%s",
        user.id, question.id, is_correct,
        f"{mastery:.2f}" if mastery is not None else "-", interval, obj.due_at,
    )
    return obj
