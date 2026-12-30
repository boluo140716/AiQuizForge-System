"""临时练习卷维护：清理无作答记录的陈旧练习卷，避免长期堆积。"""
from datetime import timedelta

from django.db.models import Exists, OuterRef
from django.utils import timezone

from .models import Quiz, QuizAttempt

PRACTICE_TTL_DAYS = 30
PRUNE_BATCH = 50


def prune_stale_practice_quizzes(user=None, days=PRACTICE_TTL_DAYS, limit=PRUNE_BATCH):
    """删除超过 days 天且没有任何 QuizAttempt 的练习卷（级联删除其副本题）。

    只删除 is_practice=True 的临时卷；有作答记录的历史卷一律保留。
    返回实际删除的测验数量。
    """
    cutoff = timezone.now() - timedelta(days=days)
    has_attempt = QuizAttempt.objects.filter(quiz_id=OuterRef("pk"))
    qs = (
        Quiz.objects.filter(is_practice=True, created_at__lt=cutoff)
        .filter(~Exists(has_attempt))
    )
    if user is not None:
        qs = qs.filter(user=user)
    ids = list(qs.values_list("id", flat=True)[:limit])
    if not ids:
        return 0
    Quiz.objects.filter(id__in=ids).delete()
    return len(ids)
