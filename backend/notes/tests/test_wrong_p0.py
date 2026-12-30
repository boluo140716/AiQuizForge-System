"""错题本 P0 修复：选项字母逆映射、JSON 数组标签筛选、回收站隔离。"""
import random

from notes.models import Notebook, Note, Quiz, Question, WrongQuestion
from notes.tests import BaseAPITestCase
from notes.variants import inverse_option_letter_map, shuffle_question_options


class WrongQuestionP0Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.notebook = Notebook.objects.create(name="错题本", user=self.user)
        self.note = Note.objects.create(
            title="错题笔记", content_md="# 错题",
            notebook=self.notebook, user=self.user, tags=["高频", "易错"],
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status="completed", question_count=1
        )

    def _make_variant_quiz(self, origin, selected_origin_letters, question_type="single"):
        """按 origin 生成打乱选项的练习卷，并返回与原字母不同的副本所选字母。"""
        expected = "".join(sorted(selected_origin_letters))
        for seed in range(50):
            options, answer, explanation = shuffle_question_options(
                origin.options, origin.answer, origin.explanation,
                question_type=question_type, rng=random.Random(seed),
            )
            letter_map = inverse_option_letter_map(origin.options, options)
            inverse = {origin_letter: variant_letter
                       for variant_letter, origin_letter in letter_map.items()}
            selected = "".join(sorted(inverse[ch] for ch in selected_origin_letters))
            if selected != expected:
                break
        practice = Quiz.objects.create(
            note=self.note, user=self.user, status="completed",
            is_practice=True, question_count=1,
        )
        variant = Question.objects.create(
            quiz=practice, stem=origin.stem, options=options, answer=answer,
            explanation=explanation, question_type=question_type,
            origin_id=origin.id,
        )
        return practice, variant, selected

    def test_single_wrong_answer_mapped_back_to_origin(self):
        """副本答错写入错题的 user_answer 必须是原题选项字母。"""
        origin = Question.objects.create(
            quiz=self.quiz, stem="单选题原题",
            options=["甲", "乙", "丙", "丁"], answer="A", explanation="选甲",
        )
        practice, variant, selected = self._make_variant_quiz(origin, "B")
        self.assertNotEqual(variant.options, origin.options)
        self.assertNotEqual(selected, "B")

        resp = self.client.post(
            f"/api/v1/quizzes/{practice.id}/attempt/",
            {"answers": [{"question_id": variant.id, "selected": selected}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        wrong = WrongQuestion.objects.get(user=self.user, question=origin)
        self.assertEqual(wrong.user_answer, "B")

        # 错题列表展示的「你的答案」与原题选项一致
        self.assertEqual(wrong.question.options, origin.options)
        self.assertTrue(wrong.question.answer in "ABCD")

    def test_multiple_wrong_answer_mapped_back_to_origin(self):
        """多选题错选的字母集合同样逆映射回原题字母并升序存储。"""
        origin = Question.objects.create(
            quiz=self.quiz, stem="多选题原题",
            options=["甲", "乙", "丙", "丁"], answer="AB",
            explanation="选甲乙", question_type="multiple",
        )
        practice, variant, selected = self._make_variant_quiz(
            origin, "AC", question_type="multiple"
        )
        resp = self.client.post(
            f"/api/v1/quizzes/{practice.id}/attempt/",
            {"answers": [{"question_id": variant.id, "selected": selected}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        wrong = WrongQuestion.objects.get(user=self.user, question=origin)
        self.assertEqual(wrong.user_answer, "AC")

    def test_variant_correct_answer_resolves_origin_wrong(self):
        """打乱选项的复习/重练卷答对后，按原题消解错题。"""
        origin = Question.objects.create(
            quiz=self.quiz, stem="待消解错题",
            options=["甲", "乙", "丙", "丁"], answer="A",
        )
        WrongQuestion.objects.create(
            user=self.user, question=origin, quiz=self.quiz, user_answer="B",
        )
        practice, variant, selected = self._make_variant_quiz(origin, "A")
        resp = self.client.post(
            f"/api/v1/quizzes/{practice.id}/attempt/",
            {"answers": [{"question_id": variant.id, "selected": selected}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(WrongQuestion.objects.filter(user=self.user, question=origin).exists())

    def test_inverse_option_letter_map_fallback(self):
        """无法一一匹配选项时返回空映射，由调用方退化为恒等。"""
        self.assertEqual(inverse_option_letter_map(["甲", "甲", "丙", "丁"],
                                                   ["甲", "甲", "丙", "丁"]), {})
        self.assertEqual(inverse_option_letter_map(["甲", "乙"], ["甲", "乙", "丙"]), {})
        self.assertEqual(inverse_option_letter_map(["甲", "乙"], ["甲", "戊"]), {})

    def test_tag_filter_list_and_repractice(self):
        """JSON 数组标签筛选在错题列表与错题重练中均生效。"""
        q = Question.objects.create(
            quiz=self.quiz, stem="高频错题",
            options=["A", "B", "C", "D"], answer="A",
        )
        WrongQuestion.objects.create(
            user=self.user, question=q, quiz=self.quiz, user_answer="B",
        )
        resp = self.client.get("/api/v1/wrong-questions/list/?tag=高频")
        self.assertEqual(resp.status_code, 200)
        results = resp.data.get("results", resp.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["question_stem"], "高频错题")

        resp = self.client.get("/api/v1/wrong-questions/list/?tag=不存在")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data.get("results", resp.data)), 0)

        resp = self.client.post(
            "/api/v1/wrong-questions/re-practice/",
            {"tag": "高频", "limit": 5}, format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["questions"]), 1)
        self.assertEqual(resp.data["questions"][0]["stem"], "高频错题")

    def test_recycle_bin_isolated(self):
        """笔记或笔记本移入回收站后，其错题不出现在列表、标签与重练中。"""
        deleted_note = Note.objects.create(
            title="回收站笔记", content_md="# 已删",
            notebook=self.notebook, user=self.user, tags=["已删标签"],
            is_deleted=True,
        )
        deleted_nb = Notebook.objects.create(
            name="回收站笔记本", user=self.user, is_deleted=True,
        )
        deleted_nb_note = Note.objects.create(
            title="回收站本内笔记", content_md="# 已删本",
            notebook=deleted_nb, user=self.user, tags=["已删本标签"],
        )
        for idx, note in enumerate((deleted_note, deleted_nb_note)):
            quiz = Quiz.objects.create(
                note=note, user=self.user, status="completed", question_count=1
            )
            q = Question.objects.create(
                quiz=quiz, stem=f"回收站题 {idx}",
                options=["A", "B", "C", "D"], answer="A",
            )
            WrongQuestion.objects.create(
                user=self.user, question=q, quiz=quiz, user_answer="B",
            )
        active_q = Question.objects.create(
            quiz=self.quiz, stem="正常错题",
            options=["A", "B", "C", "D"], answer="A",
        )
        WrongQuestion.objects.create(
            user=self.user, question=active_q, quiz=self.quiz, user_answer="B",
        )

        resp = self.client.get("/api/v1/wrong-questions/list/")
        self.assertEqual(resp.status_code, 200)
        results = resp.data.get("results", resp.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["question_stem"], "正常错题")

        resp = self.client.get("/api/v1/wrong-questions/tags/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["tags"], ["易错", "高频"])

        resp = self.client.post(
            "/api/v1/wrong-questions/re-practice/", {"limit": 50}, format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["questions"]), 1)
        self.assertEqual(resp.data["questions"][0]["stem"], "正常错题")
