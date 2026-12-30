"""自适应练习 P1 回归：打分退化、主知识点覆盖、近期冷却、组卷配置与依据。"""
from django.core.cache import cache
from django.test import SimpleTestCase

from notes.adaptive import _score_candidate, FOCUS_PRESETS, _recent_cache_key
from notes.models import (
    Notebook, Note, Quiz, Question, KnowledgePoint, QuestionKnowledgePoint,
    UserKPMastery, WrongQuestion,
)
from notes.scoring import OBSERVED_CONFIDENCE, ZPD_FLOOR, question_score
from notes.tests import BaseAPITestCase


class AdaptiveP1ScoringTests(SimpleTestCase):
    """E2 实验口径不变性与生产打分修正的纯函数验证。"""

    def test_e2_default_contract_unchanged(self):
        self.assertAlmostEqual(question_score({1: 0.5}, [1], set()), 1.0)
        self.assertAlmostEqual(question_score({1: 0.5}, [1], {1}), 0.7)
        self.assertAlmostEqual(
            question_score({1: 0.1}, [1], set(), coverage_weight=0.15),
            0.85 * 0.2 + 0.15,
        )
        self.assertAlmostEqual(
            question_score({1: 0.5, 2: 0.999}, [1, 2], set()),
            1.0,  # 默认 multi_kp_agg='max'
        )

    def test_observed_weak_beats_unseen_cold_start(self):
        kwargs = dict(
            multi_kp_agg="mean",
            observed_confidence=OBSERVED_CONFIDENCE,
            zpd_floor=ZPD_FLOOR,
        )
        observed_weak = question_score({1: 0.1}, [1], set(), **kwargs)
        unseen = question_score({}, [1], set(), **kwargs)
        self.assertGreater(observed_weak, unseen)
        self.assertGreater(question_score({1: 0.5}, [1], set(), **kwargs), observed_weak)

    def test_zpd_floor_prevents_all_zero_tie(self):
        score = question_score(
            {1: 0.001, 2: 0.999}, [1, 2], {1, 2},
            multi_kp_agg="mean", zpd_floor=ZPD_FLOOR,
        )
        self.assertGreater(score, 0.0)
        self.assertAlmostEqual(score, 0.7 * ZPD_FLOOR)

    def test_multi_kp_mean_lower_than_max(self):
        mastery = {1: 0.5, 2: 0.999}
        mean_score = question_score(
            mastery, [1, 2], set(), multi_kp_agg="mean",
            observed_confidence=OBSERVED_CONFIDENCE, zpd_floor=ZPD_FLOOR,
        )
        max_score = question_score(mastery, [1, 2], set(), multi_kp_agg="max")
        self.assertLess(mean_score, max_score)


class AdaptiveP1SelectionTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        cache.delete(_recent_cache_key(self.user))
        self.nb = Notebook.objects.create(name="自适应P1", user=self.user)
        self.note = Note.objects.create(
            title="自适应笔记", content_md="# 自适应",
            content_plain="这是一段足够长的笔记内容，用于自适应测试。" * 3,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status="completed", question_count=3,
        )
        self.kp_a = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name="ZPD知识点")
        self.kp_b = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name="已掌握知识点")
        self.kp_c = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name="薄弱知识点")
        UserKPMastery.objects.create(user=self.user, kp=self.kp_a, p_mastery=0.5)
        UserKPMastery.objects.create(user=self.user, kp=self.kp_b, p_mastery=0.95)
        UserKPMastery.objects.create(user=self.user, kp=self.kp_c, p_mastery=0.1)

        self.q1 = self._make_question("多知识点题", ["single"], [self.kp_a, self.kp_b])
        self.q2 = self._make_question("薄弱题", ["multiple"], [self.kp_c])
        self.q3 = self._make_question("已掌握题", ["true_false"], [self.kp_b])

    def _make_question(self, stem, qtypes, kps):
        q = Question.objects.create(
            quiz=self.quiz, stem=stem,
            options=["甲", "乙", "丙", "丁"], answer="A", explanation="解析",
            question_type=qtypes[0],
        )
        for kp in kps:
            QuestionKnowledgePoint.objects.create(question=q, kp=kp)
        return q

    def test_primary_kp_coverage_only(self):
        """抽中多知识点题时，只把主导 KP 计入覆盖集合。"""
        from notes.adaptive import select_adaptive_questions
        selected, covered = select_adaptive_questions(self.user, count=1)
        self.assertEqual([q.id for q in selected], [self.q1.id])
        self.assertEqual(covered, {self.kp_a.id})
        self.assertNotIn(self.kp_b.id, covered)

    def test_recent_cooldown_spreads_selection(self):
        """近期组卷抽过的原题被软降权，下一次优先抽未练过的题。"""
        from notes.adaptive import select_adaptive_questions
        first, _ = select_adaptive_questions(self.user, count=1)
        self.assertEqual([q.id for q in first], [self.q1.id])
        second, _ = select_adaptive_questions(self.user, count=1)
        self.assertEqual([q.id for q in second], [self.q2.id])
        self.assertTrue(second[0]._adaptive_selection["recently_practiced"] is False)
        self.assertTrue(first[0]._adaptive_selection["recently_practiced"] is False)

    def test_wrong_bonus_decays_with_mastery(self):
        """错题对应知识点掌握度回升后，错题加权自然衰减。"""
        WrongQuestion.objects.create(
            user=self.user, question=self.q2, quiz=self.quiz, user_answer="B",
        )
        low = _score_candidate(
            self.q2, {self.kp_c.id: 0.1}, set(), {self.q2.id}, set(),
            FOCUS_PRESETS["balanced"],
        )
        high = _score_candidate(
            self.q2, {self.kp_c.id: 0.95}, set(), {self.q2.id}, set(),
            FOCUS_PRESETS["balanced"],
        )
        self.assertGreater(low["score"], high["score"])
        self.assertIn("错题巩固", low["reasons"])
        self.assertNotIn("错题巩固", high["reasons"])

    def test_focus_and_question_types_api(self):
        resp = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"focus": "weak", "question_types": ["multiple"], "count": 2},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["focus"], "weak")
        self.assertEqual(resp.data["strategy"]["focus_label"], "薄弱巩固")
        self.assertEqual(len(resp.data["questions"]), 1)
        self.assertEqual(resp.data["questions"][0]["stem"], "薄弱题")
        self.assertEqual(len(resp.data["selection"]), 1)
        item = resp.data["selection"][0]
        self.assertIn("覆盖新知识点", item["reasons"])
        self.assertIn("最近发展区匹配", item["reasons"])
        self.assertEqual(item["kp_details"][0]["kp_name"], "薄弱知识点")

        bad_focus = self.client.post(
            "/api/v1/quizzes/adaptive/", {"focus": "unknown"}, format="json"
        )
        self.assertEqual(bad_focus.status_code, 400)
        bad_types = self.client.post(
            "/api/v1/quizzes/adaptive/", {"question_types": ["essay"]}, format="json"
        )
        self.assertEqual(bad_types.status_code, 400)

    def test_idempotent_replay_keeps_strategy(self):
        payload = {"focus": "wrong", "count": 2}
        first = self.client.post(
            "/api/v1/quizzes/adaptive/", payload, format="json",
            HTTP_IDEMPOTENCY_KEY="adaptive-p1-1",
        )
        second = self.client.post(
            "/api/v1/quizzes/adaptive/", payload, format="json",
            HTTP_IDEMPOTENCY_KEY="adaptive-p1-1",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.data["duplicated"])
        self.assertEqual(first.data["strategy"], second.data["strategy"])
        self.assertEqual(second.data["selection"], first.data["selection"])
        self.assertTrue(first.data["selection"])
