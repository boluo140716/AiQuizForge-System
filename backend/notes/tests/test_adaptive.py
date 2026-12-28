from notes.models import (
    Notebook, Note, Quiz, Question, KnowledgePoint,
    QuestionKnowledgePoint, UserKPMastery, WrongQuestion,
)
from notes.tests import BaseAPITestCase


class AdaptiveSelectionTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.notebook = Notebook.objects.create(name="自适应", user=self.user)
        self.note = Note.objects.create(
            title="自适应笔记",
            content_md="# 自适应",
            content_plain="这是一段足够长的笔记内容，用于自适应测试。" * 3,
            notebook=self.notebook,
            user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status="completed", question_count=2
        )
        self.kp_weak = KnowledgePoint.objects.create(
            user=self.user, notebook=self.notebook, name="薄弱知识点"
        )
        self.kp_strong = KnowledgePoint.objects.create(
            user=self.user, notebook=self.notebook, name="已掌握知识点"
        )
        UserKPMastery.objects.create(user=self.user, kp=self.kp_weak, p_mastery=0.5)
        UserKPMastery.objects.create(user=self.user, kp=self.kp_strong, p_mastery=0.95)

        self.q_weak = self._make_question("薄弱知识点的题目", self.kp_weak)
        self.q_strong = self._make_question("已掌握知识点的题目", self.kp_strong)

    def _make_question(self, stem, kp, quiz=None):
        q = Question.objects.create(
            quiz=quiz or self.quiz, stem=stem,
            options=["甲", "乙", "丙", "丁"], answer="A", explanation="解析",
        )
        QuestionKnowledgePoint.objects.create(question=q, kp=kp)
        return q

    def test_adaptive_prefers_weak_kp(self):
        self.q_weak.explanation = "因此 A 正确，B 错误，C 语言与 B+ 树不受影响"
        self.q_weak.save()
        resp = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"note_id": self.note.id, "count": 1},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 1)
        # 掌握度接近 0.5 的"薄弱知识点"应排在最前
        q = resp.data["questions"][0]
        self.assertEqual(q["stem"], "薄弱知识点的题目")
        # 选项被打乱后，答案仍指向原来的正确选项文本，解析字母同步重映射
        self.assertEqual(sorted(q["options"]), sorted(["甲", "乙", "丙", "丁"]))
        self.assertEqual(q["options"][ord(q["answer"]) - 65], "甲")
        self.assertIn(f"{q['answer']} 正确", q["explanation"])
        self.assertIn("C 语言与 B+ 树不受影响", q["explanation"])

        # 错题加权：略低于薄弱知识点的掌握度，因曾答错而获得加分后被优先选中
        UserKPMastery.objects.filter(user=self.user, kp=self.kp_strong).update(p_mastery=0.4)
        WrongQuestion.objects.create(
            user=self.user, question=self.q_strong, quiz=self.quiz, user_answer="B"
        )
        resp_wrong = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"note_id": self.note.id, "count": 1},
            format="json",
        )
        self.assertEqual(resp_wrong.data["questions"][0]["stem"], "已掌握知识点的题目")

        # 笔记本范围：跨笔记抽题，候选池不再局限于当前这一篇笔记
        other_note = Note.objects.create(
            title="同笔记本另一篇笔记", content_md="x", content_plain="x" * 60,
            notebook=self.notebook, user=self.user,
        )
        other_quiz = Quiz.objects.create(
            note=other_note, user=self.user, status="completed", question_count=1
        )
        self._make_question("同笔记本另一篇笔记的题目", self.kp_weak, quiz=other_quiz)
        resp_nb = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"notebook_id": self.notebook.id, "count": 3},
            format="json",
        )
        self.assertEqual(resp_nb.status_code, 200)
        stems = {item["stem"] for item in resp_nb.data["questions"]}
        self.assertIn("同笔记本另一篇笔记的题目", stems)

        # 未作答的临时练习卷不进入答题历史；练习卷回顾接口返回可读标题而不报错
        practice_id = resp_nb.data["practice_quiz_id"]
        hist = self.client.get("/api/v1/quizzes/")
        self.assertNotIn(practice_id, [q["id"] for q in hist.data])
        rev = self.client.get(f"/api/v1/quizzes/{practice_id}/review/")
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(rev.data["note_title"], "自适应练习卷")

    def test_adaptive_returns_404_when_no_questions(self):
        empty_note = Note.objects.create(
            title="空笔记", content_md="x", content_plain="x" * 60,
            notebook=self.notebook, user=self.user,
        )
        resp = self.client.post(
            "/api/v1/quizzes/adaptive/",
            {"note_id": empty_note.id, "count": 5},
            format="json",
        )
        self.assertEqual(resp.status_code, 404)
