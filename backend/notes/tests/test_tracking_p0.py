"""知识追踪与统计 P0 修复回归：并发行锁、回收站隔离、复习卷幂等/校验/选项打乱。"""
import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection, connections
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from notes.mastery import update_mastery
from notes.models import (
    KnowledgePoint, Note, Notebook, Question, QuestionKnowledgePoint,
    Quiz, ReviewSchedule, UserKPMastery,
)
from notes.srs import update_review_schedule
from notes.tests import BaseAPITestCase

User = get_user_model()


class ConcurrentTrackingP0Tests(TransactionTestCase):
    """BKT 与 SM-2 在同一用户同一知识点/题目的并发更新不应丢失。"""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="conc_user", password="concpass123", email="conc@example.com"
        )
        self.nb = Notebook.objects.create(name="并发笔记本", user=self.user)
        self.note = Note.objects.create(
            title="并发笔记", content_md="# 并发",
            content_plain="这是一段足够长的笔记内容，用于并发测试。" * 3,
            notebook=self.nb, user=self.user,
        )
        self.kp = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb, name="并发知识点"
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status="completed", question_count=1
        )
        self.question = Question.objects.create(
            quiz=self.quiz, stem="并发题",
            options=["甲", "乙", "丙", "丁"], answer="A", explanation="解析",
        )
        QuestionKnowledgePoint.objects.create(question=self.question, kp=self.kp)

    def _run_pair(self, fn):
        barrier = threading.Barrier(2)
        errors, results = [], []

        def worker(idx):
            connections.close_all()
            try:
                barrier.wait(timeout=10)
                results.append(fn(idx))
            except Exception as exc:  # 收集线程异常，便于断言具体原因
                errors.append(exc)
            finally:
                connections.close_all()

        if connection.vendor == "mysql":
            threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=30)
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
        else:
            # SQLite 不支持行锁，顺序执行仍验证累计语义
            results = [fn(0), fn(1)]
        return results

    def test_concurrent_bkt_updates_no_lost_update(self):
        self._run_pair(lambda i: update_mastery(self.user, self.kp, i == 0))
        obj = UserKPMastery.objects.get(user=self.user, kp=self.kp)
        self.assertEqual(obj.attempts, 2)
        self.assertEqual(obj.correct, 1)
        self.assertNotAlmostEqual(obj.p_mastery, 0.30, places=3)

    def test_concurrent_sm2_updates_no_lost_update(self):
        self._run_pair(lambda i: update_review_schedule(self.user, self.question, True))
        row = ReviewSchedule.objects.get(user=self.user, question=self.question)
        self.assertEqual(row.repetitions, 2)
        self.assertEqual(row.interval_days, 6)


class TrackingP0APITests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb_active = Notebook.objects.create(name="活跃笔记本", user=self.user)
        self.nb_trash = Notebook.objects.create(name="回收站笔记本", user=self.user)
        self.note_active = Note.objects.create(
            title="活跃笔记", content_md="# 活跃",
            content_plain="这是一段足够长的笔记内容，用于活跃测试。" * 3,
            notebook=self.nb_active, user=self.user,
        )
        self.note_trash = Note.objects.create(
            title="回收站笔记", content_md="# 回收",
            content_plain="这是一段足够长的笔记内容，用于回收站测试。" * 3,
            notebook=self.nb_trash, user=self.user,
        )
        self.quiz_active = Quiz.objects.create(
            note=self.note_active, user=self.user, status="completed", question_count=1
        )
        self.quiz_trash = Quiz.objects.create(
            note=self.note_trash, user=self.user, status="completed", question_count=1
        )
        self.kp_active = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb_active, name="活跃知识点"
        )
        self.kp_trash = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb_trash, name="回收站知识点"
        )
        self.q_active = Question.objects.create(
            quiz=self.quiz_active, stem="活跃题",
            options=["甲", "乙", "丙", "丁"], answer="B",
            explanation="解析：B 正确，A、C、D 错误",
        )
        self.q_trash = Question.objects.create(
            quiz=self.quiz_trash, stem="回收站题",
            options=["甲", "乙", "丙", "丁"], answer="A", explanation="解析",
        )
        QuestionKnowledgePoint.objects.create(question=self.q_active, kp=self.kp_active)
        QuestionKnowledgePoint.objects.create(question=self.q_trash, kp=self.kp_trash)
        UserKPMastery.objects.create(user=self.user, kp=self.kp_active, p_mastery=0.7)
        UserKPMastery.objects.create(user=self.user, kp=self.kp_trash, p_mastery=0.9)
        due = timezone.now() - timedelta(days=1)
        ReviewSchedule.objects.create(user=self.user, question=self.q_active, due_at=due)
        ReviewSchedule.objects.create(user=self.user, question=self.q_trash, due_at=due)
        # 笔记本移入回收站：其知识点不应出现在统计中；笔记软删除：其题不应出现在到期复习
        self.nb_trash.is_deleted = True
        self.nb_trash.save(update_fields=["is_deleted"])

    def test_mastery_and_review_exclude_trash(self):
        m = self.client.get("/api/v1/learning/mastery/")
        self.assertEqual(m.status_code, 200)
        names = [r["kp_name"] for r in m.data["mastery"]]
        self.assertIn("活跃知识点", names)
        self.assertNotIn("回收站知识点", names)

        due = self.client.get("/api/v1/learning/review/due/")
        self.assertEqual(due.status_code, 200)
        self.assertEqual(due.data["due_count"], 1)
        self.assertEqual([i["stem"] for i in due.data["items"]], ["活跃题"])

        practice = self.client.post("/api/v1/learning/review/practice/", {"count": 10})
        self.assertEqual(practice.status_code, 200)
        self.assertEqual(practice.data["count"], 1)
        self.assertEqual([q["stem"] for q in practice.data["questions"]], ["活跃题"])

    def test_trash_note_only_excluded_from_review(self):
        # 仅软删除笔记、不删笔记本：知识点保留，但复习到期题排除
        self.nb_trash.is_deleted = False
        self.nb_trash.save(update_fields=["is_deleted"])
        self.note_trash.is_deleted = True
        self.note_trash.save(update_fields=["is_deleted"])
        names = [r["kp_name"] for r in self.client.get("/api/v1/learning/mastery/").data["mastery"]]
        self.assertIn("回收站知识点", names)
        due = self.client.get("/api/v1/learning/review/due/")
        self.assertEqual(due.data["due_count"], 1)
        self.assertEqual([i["stem"] for i in due.data["items"]], ["活跃题"])

    def test_review_count_strict_validation(self):
        for raw in ("abc", 0, 51, True, None):
            resp = self.client.post(
                "/api/v1/learning/review/practice/", {"count": raw}, format="json"
            )
            self.assertEqual(resp.status_code, 400, f"count={raw!r}")
        self.assertEqual(
            self.client.post("/api/v1/learning/review/practice/", {"count": 1}).status_code,
            200,
        )

    def test_review_practice_idempotency(self):
        before = Quiz.objects.count()
        first = self.client.post(
            "/api/v1/learning/review/practice/", {"count": 10}, format="json",
            HTTP_IDEMPOTENCY_KEY="review-idem-1",
        )
        second = self.client.post(
            "/api/v1/learning/review/practice/", {"count": 10}, format="json",
            HTTP_IDEMPOTENCY_KEY="review-idem-1",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["practice_quiz_id"], second.data["practice_quiz_id"])
        self.assertFalse(first.data.get("duplicated", False))
        self.assertTrue(second.data["duplicated"])
        self.assertEqual(Quiz.objects.count(), before + 1)
        self.assertEqual(len(first.data["questions"]), len(second.data["questions"]))

    def test_review_practice_shuffles_options_and_remaps_explanation(self):
        resp = self.client.post("/api/v1/learning/review/practice/", {"count": 10})
        self.assertEqual(resp.status_code, 200)
        new_q = resp.data["questions"][0]
        self.assertNotEqual(new_q["options"], self.q_active.options)
        old_index = ord(self.q_active.answer) - 65
        new_index = ord(new_q["answer"]) - 65
        self.assertEqual(new_q["options"][new_index], self.q_active.options[old_index])
        self.assertNotEqual(new_q["explanation"], self.q_active.explanation)
        self.assertIn(new_q["answer"], new_q["explanation"])
        self.assertEqual(Question.objects.get(id=new_q["id"]).origin_id, self.q_active.id)
