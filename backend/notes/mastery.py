"""BKT（贝叶斯知识追踪）：维护"用户 × 知识点"的掌握概率。"""
import logging

from django.db import IntegrityError, transaction
from django.utils import timezone

from notes.bkt import bkt_update
from notes.models import UserKPMastery

logger = logging.getLogger(__name__)

# p_guess 是知识点级猜测基线（默认 0.25），题型按倍率缩放：
# 单选 0.25、多选 0.10（严格全对更难靠蒙）、判断 0.50（二选一）
P_GUESS_BASELINE = 0.25
P_GUESS_TYPE_FACTOR = {
    "single": 1.0,
    "multiple": 0.4,
    "true_false": 2.0,
}
P_GUESS_BY_TYPE = {
    k: round(P_GUESS_BASELINE * v, 4) for k, v in P_GUESS_TYPE_FACTOR.items()
}

# 置信度先验：作答 attempts 次后 confidence = attempts / (attempts + 5)
CONFIDENCE_PRIOR = 5
# 长期未复习的掌握度半衰期（天）：超过该时长后 p 向 p_init 回归一半
MASTERY_DECAY_HALF_LIFE_DAYS = 60


def effective_p_guess(kp_guess_baseline: float, question_type: str) -> float:
    """按知识点猜测基线与题型倍率求本次 BKT 实际猜测概率。"""
    factor = P_GUESS_TYPE_FACTOR.get(question_type, P_GUESS_TYPE_FACTOR["single"])
    return min(0.95, max(0.01, round(kp_guess_baseline * factor, 4)))


def mastery_confidence(attempts: int) -> float:
    """样本量置信度：低样本（1 题）约 0.17，5 题 0.50，20 题 0.80。"""
    return round(max(0, attempts) / (max(0, attempts) + CONFIDENCE_PRIOR), 4)


def confidence_label(attempts: int) -> str:
    """低/中/高样本档位，与 mastery_confidence 阈值保持一致。"""
    c = mastery_confidence(attempts)
    if c < 0.5:
        return "low"
    if c < 0.8:
        return "medium"
    return "high"


def decay_mastery(p_mastery: float, p_init: float, elapsed_days: float,
                  half_life: float = MASTERY_DECAY_HALF_LIFE_DAYS) -> float:
    """长期未复习时掌握度向初始先验指数回归；间隔很短时保持不变。"""
    if elapsed_days <= 0 or half_life <= 0:
        return p_mastery
    return p_init + (p_mastery - p_init) * (0.5 ** (elapsed_days / half_life))


def update_mastery(user, kp, is_correct: bool, question_type: str = "single") -> float:
    """按一次答题结果更新掌握度，返回更新后的 p。

    p_guess 以 UserKPMastery.p_guess 为基线按题型缩放（单选 0.25、多选 0.10、判断 0.50）。
    超过半衰期未复习的旧掌握度先向 p_init 衰减，再作为本次 BKT 的先验。
    """
    with transaction.atomic():
        # 行锁串行化同一「用户 × 知识点」的并发答题，避免读旧值覆盖丢失更新
        obj = (
            UserKPMastery.objects.select_for_update()
            .filter(user=user, kp=kp)
            .first()
        )
        if obj is None:
            try:
                with transaction.atomic():
                    obj = UserKPMastery.objects.create(user=user, kp=kp)
            except IntegrityError:
                # 并发首次创建撞唯一约束：回滚 savepoint 后重新加锁读取
                obj = UserKPMastery.objects.select_for_update().get(user=user, kp=kp)

        elapsed_days = (timezone.now() - obj.updated_at).total_seconds() / 86400.0
        old_p = decay_mastery(obj.p_mastery, obj.p_init, elapsed_days)
        if abs(old_p - obj.p_mastery) > 1e-6:
            logger.info(
                "BKT 时间衰减 user=%s kp=%s 间隔 %.1f 天: %.3f -> %.3f",
                user.id, kp.id, elapsed_days, obj.p_mastery, old_p,
            )
        p_guess = effective_p_guess(obj.p_guess, question_type)

        new_p = bkt_update(
            old_p,
            is_correct,
            p_transit=obj.p_transit,
            p_slip=obj.p_slip,
            p_guess=p_guess,
        )

        obj.p_mastery = new_p
        obj.attempts += 1
        if is_correct:
            obj.correct += 1
        obj.save(update_fields=["p_mastery", "attempts", "correct", "updated_at"])

    logger.info(
        "BKT 更新 user=%s kp=%s type=%s correct=%s: %.3f -> %.3f (guess=%.3f)",
        user.id, kp.id, question_type, is_correct, old_p, new_p, p_guess,
    )
    return new_p
