"""自适应练习 P2 回归：参数容错、覆盖详情、增量选题等价性与策略留痕。"""
import random
from unittest.mock import patch

from django.core.cache import cache

from notes import adaptive
from notes.adaptive import (
    FOCUS_PRESETS, _recent_cache_key, _score_candidate, select_adaptive_questions,
)
from notes.models import (
    Notebook, Note, Quiz, Question, KnowledgePoint, QuestionKnowledgePoint,
    UserKPMastery,
)
from notes.tests import BaseAPITestCase


class AdaptiveP2Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        cache.delete(_recent_cache_key(self.user))
        self.nb = Notebook.objects.create(name="自适应P2", user=self.user)
        self.note = Note.objects.create(
            title="自适应笔记", content_md="# 自适应",
            content_plain="这是一段足够长的笔记内容，用于自适应测试。" * 3,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status="completed", question_count=4,
        )
        self.kp_a = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name="ZPD知识点")
        self.kp_b = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name="已掌握知识点")
        self.kp_c = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name="薄弱知识点")
        UserKPMastery.objects.create(user=self.user, kp=self.kp_a, p_mastery=0.5)
        UserKPMastery.objects.create(user=self.user, kp=self.kp_b, p_mastery=0.95)
        UserKPMastery.objects.create(user=self.user, kp=self.kp_c, p_mastery=0.1)

        self.q1 = self._make_question("ZPD题", [self.kp_a])
        self.q2 = self._make_question("薄弱题", [self.kp_c])
        self.q3 = self._make_question("已掌握题", [self.kp_b])
        self.q4 = self._make_question("混合题", [self.kp_a, self.kp_b])

    def _make_question(self, stem, kps, qtype="single"):
        q = Question.objects.create(
            quiz=self.quiz, stem=stem,
            options=["甲", "乙", "丙", "丁"], answer="A", explanation="解析",
            question_type=qtype,
        )
        for kp in kps:
            QuestionKnowledgePoint.objects.create(question=q, kp=kp)
        return q

    def test_count_validation_rejects_invalid_values(self):
        """题量非法或越界返回 400 明确提示，不再静默回退或截断。"""
        for bad in ("abc", 1.5, True, 0, 21, -3):
            resp = self.client.post(
                "/api/v1/quizzes/adaptive/", {"count": bad}, format="json"
            )
            self.assertEqual(resp.status_code, 400, bad)
            self.assertIn("1—20", resp.data["detail"])

        good = self.client.post(
            "/api/v1/quizzes/adaptive/", {"count": "2"}, format="json"
        )
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.data["count"], 2)

    def test_insufficient_candidates_returns_warning(self):
        """候选不足时返回请求题量、实际题量与提示文案。"""
        resp = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"count": 10, "question_types": ["true_false"]},
            format="json",
        )
        self.assertEqual(resp.status_code, 404)

        resp = self.client.post("/api/v1/quizzes/adaptive/", {"count": 10}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["requested_count"], 10)
        self.assertEqual(resp.data["count"], 4)
        self.assertTrue(resp.data["insufficient"])
        self.assertIn("4 道可用题", resp.data["warnings"][0])

        cache.delete(_recent_cache_key(self.user))
        enough = self.client.post("/api/v1/quizzes/adaptive/", {"count": 3}, format="json")
        self.assertEqual(enough.status_code, 200)
        self.assertEqual(enough.data["requested_count"], 3)
        self.assertFalse(enough.data["insufficient"])
        self.assertEqual(enough.data["warnings"], [])

    def test_covered_kps_detail_and_idempotent_replay(self):
        """覆盖知识点带名称与掌握度，幂等回放与首次响应一致。"""
        first = self.client.post(
            "/api/v1/quizzes/adaptive/", {"count": 3}, format="json",
            HTTP_IDEMPOTENCY_KEY="adaptive-p2-1",
        )
        second = self.client.post(
            "/api/v1/quizzes/adaptive/", {"count": 3}, format="json",
            HTTP_IDEMPOTENCY_KEY="adaptive-p2-1",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        covered = first.data["covered_kps"]
        self.assertTrue(covered)
        self.assertEqual(
            {c["kp_id"] for c in covered}, set(first.data["covered_kp_ids"])
        )
        for item in covered:
            self.assertIn("kp_name", item)
            self.assertIn("mastery", item)
            self.assertIn("observed", item)
        self.assertEqual(second.data["covered_kps"], covered)
        self.assertEqual(second.data["selection"], first.data["selection"])
        self.assertEqual(second.data["warnings"], first.data["warnings"])

    def test_incremental_selection_equals_greedy_reference(self):
        """增量堆贪心与逐轮全量重算结果完全一致，且静态特征只预聚合一次。"""
        preset = FOCUS_PRESETS["balanced"]
        for seed in (1, 7, 42):
            cache.delete(_recent_cache_key(self.user))
            mastery = adaptive._mastery_map(self.user)
            wrong_ids = adaptive._wrong_origin_ids(self.user)
            recent_ids = adaptive._recent_origin_ids(self.user)

            # 逐轮全量重算参考实现（P1 口径）
            random.seed(seed)
            reference = list(Question.objects.filter(
                quiz__user=self.user, quiz__status="completed", origin__isnull=True
            ).prefetch_related("kp_links__kp").order_by("-id"))
            random.shuffle(reference)
            ref_selected, ref_covered = [], set()
            while reference and len(ref_selected) < 3:
                scored = [
                    (_score_candidate(q, mastery, ref_covered, wrong_ids, recent_ids, preset), q)
                    for q in reference
                ]
                scored.sort(key=lambda item: item[0]["score"], reverse=True)
                detail, question = scored[0]
                ref_selected.append((question.id, detail["score"], detail["reasons"]))
                reference.remove(question)
                if detail["primary_kp_id"] is not None:
                    ref_covered.add(detail["primary_kp_id"])

            # 增量堆实现
            random.seed(seed)
            with patch.object(adaptive, "_candidate_features",
                              wraps=adaptive._candidate_features) as feat_spy, \
                 patch.object(adaptive, "_evaluate_features",
                              wraps=adaptive._evaluate_features) as eval_spy:
                selected, covered = select_adaptive_questions(
                    self.user, count=3, record_recent=False,
                )
            actual = [
                (q.id, q._adaptive_selection["score"], q._adaptive_selection["reasons"])
                for q in selected
            ]
            self.assertEqual(actual, ref_selected)
            self.assertEqual(covered, ref_covered)
            # 静态特征只预聚合一次（4 个候选），增量重算次数严格小于 4×3
            self.assertEqual(feat_spy.call_count, 4)
            self.assertLess(eval_spy.call_count, 4 * 3)

    def test_strategy_trace_persisted_and_queryable(self):
        """策略、覆盖知识点与逐题选题分写入 Quiz.adaptive_strategy 并可追溯。"""
        resp = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"count": 2, "focus": "weak"}, format="json",
        )
        self.assertEqual(resp.status_code, 200)
        quiz_id = resp.data["practice_quiz_id"]
        quiz = Quiz.objects.get(id=quiz_id)
        trace = quiz.adaptive_strategy
        self.assertEqual(trace["focus"], "weak")
        self.assertEqual(trace["focus_label"], "薄弱巩固")
        self.assertEqual(trace["target"], FOCUS_PRESETS["weak"]["target"])
        self.assertEqual(trace["requested_count"], 2)
        self.assertEqual(len(trace["selection"]), 2)
        self.assertEqual(trace["covered_kps"], resp.data["covered_kps"])
        for item in trace["selection"]:
            self.assertIn("score", item)
            self.assertIn("kp_details", item)
            self.assertIn("reasons", item)

        detail = self.client.get(f"/api/v1/quizzes/{quiz_id}/adaptive-strategy/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["selection"], trace["selection"])
        self.assertTrue(detail.data["is_practice"])

        # 普通测验无留痕
        no_trace = self.client.get(f"/api/v1/quizzes/{self.quiz.id}/adaptive-strategy/")
        self.assertEqual(no_trace.status_code, 404)

        # 他人不可查看
        from users.models import User
        other = User.objects.create_user(
            username="p2other", email="p2other@example.com", password="StrongPass123!"
        )
        self.client.force_authenticate(other)
        self.assertEqual(
            self.client.get(f"/api/v1/quizzes/{quiz_id}/adaptive-strategy/").status_code,
            404,
        )
