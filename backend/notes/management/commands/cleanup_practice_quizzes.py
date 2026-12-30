"""清理陈旧临时练习卷：python manage.py cleanup_practice_quizzes [--days 30] [--limit 50] [--dry-run]"""
from django.core.management.base import BaseCommand

from notes.practice import prune_stale_practice_quizzes


class Command(BaseCommand):
    help = "删除超过保留期且无作答记录的临时练习卷（自适应/错题重练/复习卷）"

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30, help="保留天数，默认 30")
        parser.add_argument("--limit", type=int, default=50, help="单次最多删除数量，默认 50")
        parser.add_argument("--dry-run", action="store_true", help="只统计不删除")

    def handle(self, *args, **options):
        if options["dry_run"]:
            from datetime import timedelta
            from django.db.models import Exists, OuterRef
            from django.utils import timezone
            from notes.models import Quiz, QuizAttempt

            cutoff = timezone.now() - timedelta(days=options["days"])
            qs = Quiz.objects.filter(is_practice=True, created_at__lt=cutoff).filter(
                ~Exists(QuizAttempt.objects.filter(quiz_id=OuterRef("pk")))
            )
            self.stdout.write(f"待清理练习卷：{qs.count()} 个（dry-run）")
            return
        deleted = prune_stale_practice_quizzes(days=options["days"], limit=options["limit"])
        self.stdout.write(self.style.SUCCESS(f"已清理临时练习卷：{deleted} 个"))
