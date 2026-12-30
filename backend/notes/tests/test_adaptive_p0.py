"""自适应练习 P0 修复回归：练习卷历史隔离、组卷幂等与范围一致性。"""
from notes.models import (
    Notebook, Note, Quiz, Question, KnowledgePoint, QuestionKnowledgePoint,
)
from notes.tests import BaseAPITestCase


class AdaptiveP0Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb1 = Notebook.objects.create(name="笔记本一", user=self.user)
        self.nb2 = Notebook.objects.create(name="笔记本二", user=self.user)
        self.note = Note.objects.create(
            title="自适应笔记", content_md="# 自适应",
            content_plain="这是一段足够长的笔记内容，用于自适应测试。" * 3,
            notebook=self.nb1, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status="completed", question_count=2,
        )
        self.kp = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb1, name="知识点甲",
        )
        for stem in ("题目甲", "题目乙"):
            q = Question.objects.create(
                quiz=self.quiz, stem=stem,
                options=["甲", "乙", "丙", "丁"], answer="A", explanation="解析",
            )
            QuestionKnowledgePoint.objects.create(question=q, kp=self.kp)

    def test_unanswered_note_scoped_practice_excluded_from_history(self):
        """绑定 note 的未作答练习卷也不混入测验历史；作答后才出现并带 is_practice 标记。"""
        resp = self.client.post("/api/v1/quizzes/adaptive/", {"note_id": self.note.id, "count": 2})
        self.assertEqual(resp.status_code, 200)
        practice_id = resp.data["practice_quiz_id"]

        history = self.client.get("/api/v1/quizzes/").data
        self.assertNotIn(practice_id, [row["id"] for row in history])

        questions = self.client.get(f"/api/v1/quizzes/{practice_id}/questions/").data
        answers = [{"question_id": q["id"], "selected": "A"} for q in questions]
        attempt = self.client.post(
            f"/api/v1/quizzes/{practice_id}/attempt/",
            {"answers": answers}, format="json",
        )
        self.assertEqual(attempt.status_code, 200)

        history = self.client.get("/api/v1/quizzes/").data
        row = next(r for r in history if r["id"] == practice_id)
        self.assertTrue(row["is_practice"])
        self.assertEqual(row["note_id"], self.note.id)

    def test_adaptive_idempotency_key_reuses_same_practice(self):
        """相同 Idempotency-Key 的重复请求返回同一练习卷，不重复落库。"""
        before = Quiz.objects.count()
        payload = {"notebook_id": self.nb1.id, "count": 2}
        first = self.client.post(
            "/api/v1/quizzes/adaptive/", payload, format="json",
            HTTP_IDEMPOTENCY_KEY="adaptive-key-1",
        )
        second = self.client.post(
            "/api/v1/quizzes/adaptive/", payload, format="json",
            HTTP_IDEMPOTENCY_KEY="adaptive-key-1",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertNotIn("duplicated", first.data)
        self.assertTrue(second.data["duplicated"])
        self.assertEqual(first.data["practice_quiz_id"], second.data["practice_quiz_id"])
        self.assertEqual(
            [q["stem"] for q in first.data["questions"]],
            [q["stem"] for q in second.data["questions"]],
        )
        self.assertEqual(Quiz.objects.count(), before + 1)
        self.assertEqual(second.data["notebook_id"], self.nb1.id)

        # 新幂等键会生成新练习卷（主动「再练一组」）
        third = self.client.post(
            "/api/v1/quizzes/adaptive/", payload, format="json",
            HTTP_IDEMPOTENCY_KEY="adaptive-key-2",
        )
        self.assertEqual(third.status_code, 200)
        self.assertNotEqual(third.data["practice_quiz_id"], first.data["practice_quiz_id"])
        self.assertEqual(Quiz.objects.count(), before + 2)

    def test_note_notebook_conflict_returns_400(self):
        """同时指定 note_id 与 notebook_id 但二者不匹配时，明确报范围冲突。"""
        resp = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"note_id": self.note.id, "notebook_id": self.nb2.id, "count": 2},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("不属于", resp.data["detail"])

    def test_adaptive_response_returns_scope(self):
        """响应回传组卷范围，供前端「再练一组」沿用。"""
        by_note = self.client.post(
            "/api/v1/quizzes/adaptive/", {"note_id": self.note.id, "count": 1}
        )
        self.assertEqual(by_note.status_code, 200)
        self.assertEqual(by_note.data["note_id"], self.note.id)
        self.assertIsNone(by_note.data["notebook_id"])

        all_scope = self.client.post("/api/v1/quizzes/adaptive/", {"count": 1})
        self.assertEqual(all_scope.status_code, 200)
        self.assertIsNone(all_scope.data["note_id"])
        self.assertIsNone(all_scope.data["notebook_id"])
