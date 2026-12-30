"""知识追踪与统计 P1 回归：置信度、BKT 参数语义与衰减、总览与曲线筛选。"""
from datetime import timedelta

from django.utils import timezone

from notes.bkt import bkt_update
from notes.mastery import (
    P_GUESS_BY_TYPE, confidence_label, decay_mastery, effective_p_guess,
    mastery_confidence, update_mastery,
)
from notes.models import (
    KnowledgePoint, Note, Notebook, Quiz, QuizAttempt, Question,
    UserKPMastery,
)
from notes.tests import BaseAPITestCase


class TrackingP1UnitTests(BaseAPITestCase):
    def test_p_guess_baseline_and_type_factors(self):
        self.assertEqual(P_GUESS_BY_TYPE["single"], 0.25)
        self.assertEqual(P_GUESS_BY_TYPE["multiple"], 0.10)
        self.assertEqual(P_GUESS_BY_TYPE["true_false"], 0.50)
        self.assertEqual(effective_p_guess(0.25, "single"), 0.25)
        self.assertEqual(effective_p_guess(0.25, "multiple"), 0.10)
        self.assertEqual(effective_p_guess(0.25, "true_false"), 0.50)
        # 基线变化时按同一题型倍率缩放
        self.assertEqual(effective_p_guess(0.20, "single"), 0.20)
        self.assertEqual(effective_p_guess(0.20, "multiple"), 0.08)
        self.assertEqual(effective_p_guess(0.20, "true_false"), 0.40)

    def test_confidence_and_labels(self):
        self.assertEqual(mastery_confidence(0), 0.0)
        self.assertEqual(mastery_confidence(5), 0.5)
        self.assertEqual(mastery_confidence(20), 0.8)
        self.assertEqual(confidence_label(4), "low")
        self.assertEqual(confidence_label(5), "medium")
        self.assertEqual(confidence_label(20), "high")

    def test_decay_mastery_towards_init(self):
        self.assertEqual(decay_mastery(0.8, 0.3, 0), 0.8)
        self.assertAlmostEqual(decay_mastery(0.8, 0.3, 60), 0.55, places=4)
        self.assertLess(decay_mastery(0.8, 0.3, 120), decay_mastery(0.8, 0.3, 60))
        self.assertGreater(decay_mastery(0.8, 0.3, 120), 0.3)

    def test_long_gap_decays_before_bkt_update(self):
        nb = Notebook.objects.create(name="衰减笔记本", user=self.user)
        kp = KnowledgePoint.objects.create(user=self.user, notebook=nb, name="衰减知识点")
        obj = UserKPMastery.objects.create(
            user=self.user, kp=kp, p_mastery=0.8, attempts=5, correct=4
        )
        UserKPMastery.objects.filter(pk=obj.pk).update(
            updated_at=timezone.now() - timedelta(days=120)
        )
        new_p = update_mastery(self.user, kp, True, "single")
        without_decay = bkt_update(0.8, True, p_transit=0.15, p_slip=0.10, p_guess=0.25)
        self.assertLess(new_p, without_decay)
        obj.refresh_from_db()
        self.assertEqual(obj.attempts, 6)


class TrackingP1APITests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb1 = Notebook.objects.create(name="统计A", user=self.user)
        self.nb2 = Notebook.objects.create(name="统计B", user=self.user)
        self.note1 = Note.objects.create(
            title="统计笔记A", content_md="# A", content_plain="足够长的笔记内容。" * 3,
            notebook=self.nb1, user=self.user,
        )
        self.note2 = Note.objects.create(
            title="统计笔记B", content_md="# B", content_plain="足够长的笔记内容。" * 3,
            notebook=self.nb2, user=self.user,
        )
        self.kp_stable = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb1, name="稳定薄弱点"
        )
        self.kp_cold = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb2, name="冷启动薄弱点"
        )
        self.kp_mastered = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb1, name="已掌握点"
        )
        UserKPMastery.objects.create(
            user=self.user, kp=self.kp_stable,
            p_mastery=0.22, attempts=20, correct=8, p_guess=0.25,
        )
        UserKPMastery.objects.create(
            user=self.user, kp=self.kp_cold,
            p_mastery=0.22, attempts=1, correct=0, p_guess=0.25,
        )
        UserKPMastery.objects.create(
            user=self.user, kp=self.kp_mastered,
            p_mastery=0.85, attempts=10, correct=9, p_guess=0.25,
        )
        self.quiz1 = Quiz.objects.create(
            note=self.note1, user=self.user, status="completed", question_count=2
        )
        self.quiz2 = Quiz.objects.create(
            note=self.note2, user=self.user, status="completed", question_count=2
        )
        self.practice = Quiz.objects.create(
            note=None, user=self.user, status="completed",
            question_count=1, is_practice=True,
        )
        old_attempt = QuizAttempt.objects.create(
            quiz=self.quiz1, user=self.user, score=1, total=2, correct_rate=0.5,
            answers_detail=[],
        )
        # completed_at 是 auto_now_add，创建后显式回拨以覆盖时间范围筛选
        QuizAttempt.objects.filter(pk=old_attempt.pk).update(
            completed_at=timezone.now() - timedelta(days=15)
        )
        QuizAttempt.objects.create(
            quiz=self.quiz2, user=self.user, score=2, total=2, correct_rate=1.0,
            answers_detail=[],
        )
        QuizAttempt.objects.create(
            quiz=self.practice, user=self.user, score=0, total=1, correct_rate=0.0,
            answers_detail=[],
        )

    def test_mastery_api_returns_confidence_and_bkt_params(self):
        resp = self.client.get("/api/v1/learning/mastery/")
        self.assertEqual(resp.status_code, 200)
        rows = {r["kp_name"]: r for r in resp.data["mastery"]}
        stable = rows["稳定薄弱点"]
        cold = rows["冷启动薄弱点"]
        self.assertEqual(stable["confidence"], 0.8)
        self.assertEqual(stable["confidence_label"], "high")
        self.assertEqual(cold["confidence"], 0.1667)
        self.assertEqual(cold["confidence_label"], "low")
        self.assertEqual(stable["accuracy"], 0.4)
        for key in ("p_init", "p_transit", "p_slip", "p_guess", "updated_at"):
            self.assertIn(key, stable)
        self.assertIn("scope_note", resp.data)

    def test_overview_metrics_exclude_practice_and_trash(self):
        resp = self.client.get("/api/v1/learning/overview/")
        self.assertEqual(resp.status_code, 200)
        d = resp.data
        self.assertEqual(d["total_quizzes"], 2)
        self.assertEqual(d["total_answers"], 4)
        self.assertEqual(d["total_correct"], 3)
        self.assertEqual(d["avg_correct_rate_pct"], 75.0)
        self.assertEqual(d["total_kps"], 3)
        self.assertEqual(d["mastered_kps"], 1)
        self.assertEqual(d["weak_kps"], 2)
        self.assertEqual(d["low_confidence_kps"], 1)
        self.assertIn("scope_note", d)

        # 笔记本进回收站后，总览里的知识点统计同步排除
        self.nb2.is_deleted = True
        self.nb2.save(update_fields=["is_deleted"])
        resp2 = self.client.get("/api/v1/learning/overview/")
        self.assertEqual(resp2.data["total_kps"], 2)
        self.assertEqual(resp2.data["weak_kps"], 1)

    def test_curve_filters_and_trend(self):
        resp = self.client.get("/api/v1/learning/curve/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 2)
        self.assertEqual(resp.data["trend"]["direction"], "up")
        self.assertEqual(resp.data["trend"]["delta_pct_points"], 50.0)
        self.assertEqual(resp.data["curve"][0]["correct_rate_pct"], 50.0)
        self.assertEqual(resp.data["curve"][1]["correct_rate_pct"], 100.0)
        self.assertIn("scope_note", resp.data)

        resp7 = self.client.get("/api/v1/learning/curve/?days=7")
        self.assertEqual(resp7.data["count"], 1)
        self.assertEqual(resp7.data["days"], 7)

        resp_nb = self.client.get(f"/api/v1/learning/curve/?notebook_id={self.nb1.id}")
        self.assertEqual(resp_nb.data["count"], 1)
        self.assertEqual(resp_nb.data["curve"][0]["score"], 1)

        resp_practice = self.client.get("/api/v1/learning/curve/?include_practice=1")
        self.assertEqual(resp_practice.data["count"], 3)
        self.assertEqual(resp_practice.data["curve"][-1]["quiz_type"], "practice")

        self.assertEqual(self.client.get("/api/v1/learning/curve/?days=0").status_code, 400)
        self.assertEqual(self.client.get("/api/v1/learning/curve/?notebook_id=abc").status_code, 400)
