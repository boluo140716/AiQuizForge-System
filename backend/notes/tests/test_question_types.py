"""单选题、多选题、判断题：判分、变体、生成接口与闭环兼容性测试。"""
import json
from unittest.mock import patch

from notes.models import (
    KnowledgePoint, Note, Notebook, Question, QuestionKnowledgePoint, Quiz,
    ReviewSchedule, UserKPMastery, WrongQuestion,
)
from notes.grading import grade_answer, normalize_answer
from notes.tests import BaseAPITestCase
from notes.variants import shuffle_question_options


class GradingPureFunctionTests(BaseAPITestCase):
    def test_grade_answer_three_types(self):
        self.assertTrue(grade_answer('single', 'C', 'c'))
        self.assertFalse(grade_answer('single', 'C', 'CD'))
        self.assertTrue(grade_answer('multiple', 'ABD', 'DBA'))
        self.assertFalse(grade_answer('multiple', 'ABD', 'AB'))  # 严格全对才得分
        self.assertFalse(grade_answer('multiple', 'ABD', 'ABCD'))
        self.assertTrue(grade_answer('true_false', 'A', 'a'))
        self.assertFalse(grade_answer('true_false', 'A', 'B'))
        self.assertFalse(grade_answer('multiple', 'ABD', ''))
        self.assertEqual(normalize_answer('CBA'), 'ABC')

    def test_shuffle_multiple_keeps_answer_semantics(self):
        options = ['甲', '乙', '丙', '丁']
        explanation = 'A 与 C 正确，B、D 错误。'
        new_options, new_answer, new_explanation = shuffle_question_options(
            options, 'AC', explanation, question_type='multiple'
        )
        self.assertEqual(sorted(new_options), sorted(options))
        self.assertEqual(len(new_answer), 2)
        idx_a = new_options.index('甲')
        idx_c = new_options.index('丙')
        self.assertEqual(set(new_answer), {chr(65 + idx_a), chr(65 + idx_c)})
        # 解析中的字母同步重映射，不出现旧的 A/C 组合
        self.assertIn(chr(65 + idx_a), new_explanation)
        self.assertIn(chr(65 + idx_c), new_explanation)

    def test_shuffle_true_false_swaps_answer(self):
        for _ in range(5):
            opts, answer, _ = shuffle_question_options(
                ['正确', '错误'], 'A', 'A 正确。', question_type='true_false'
            )
            self.assertEqual(answer, 'A' if opts[0] == '正确' else 'B')


class QuestionTypeAPITests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.notebook = Notebook.objects.create(name='系统', user=self.user)
        content = '进程是操作系统进行资源分配的基本单位，调度算法分为抢占式和非抢占式。' * 3
        self.note = Note.objects.create(
            title='操作系统笔记', content_md=content, content_plain=content,
            notebook=self.notebook, user=self.user
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status='completed', question_count=3
        )
        self.kp = KnowledgePoint.objects.create(name='进程调度', user=self.user)
        self.q_single = Question.objects.create(
            quiz=self.quiz, stem='哪种算法属于非抢占式？',
            options=['RR', 'MLFQ', 'FCFS', 'SRTF'], answer='C',
            explanation='FCFS 不抢占。', question_type='single'
        )
        self.q_multi = Question.objects.create(
            quiz=self.quiz, stem='以下说法正确的是？',
            options=['FCFS 非抢占', '时间片小开销大', 'RR 非抢占', 'SJF 需预知长度'],
            answer='ABD', explanation='A、B、D 正确。', question_type='multiple'
        )
        self.q_tf = Question.objects.create(
            quiz=self.quiz, stem='RR 的时间片越小，上下文切换开销越大。',
            options=['正确', '错误'], answer='A',
            explanation='A 正确，切换更频繁。', question_type='true_false'
        )
        for q in (self.q_single, self.q_multi, self.q_tf):
            QuestionKnowledgePoint.objects.create(question=q, kp=self.kp)
        UserKPMastery.objects.create(user=self.user, kp=self.kp, p_mastery=0.30)

    @patch('notes.task.generate_quiz.delay')
    def test_generate_records_question_types(self, mock_delay):
        mock_delay.return_value.id = 'fake-task'
        resp = self.client.post(
            f'/api/v1/quizzes/generate/{self.note.id}/',
            data=json.dumps({'question_count': 5, 'question_types': ['single', 'multiple', 'true_false']}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 202)
        quiz = Quiz.objects.get(id=resp.data['quiz_id'])
        self.assertEqual(quiz.question_types, ['single', 'multiple', 'true_false'])
        # 同一笔记已有进行中任务会被复用；先把上一份模拟为已完成，再发起新配置
        Quiz.objects.filter(id=quiz.id).update(status='completed')

        resp2 = self.client.post(
            f'/api/v1/quizzes/generate/{self.note.id}/',
            data=json.dumps({'question_count': 5}),
            content_type='application/json',
        )
        self.assertEqual(resp2.status_code, 202)
        self.assertEqual(Quiz.objects.get(id=resp2.data['quiz_id']).question_types, ['single'])

    def test_attempt_grades_mixed_types_and_updates_mastery(self):
        resp = self.client.post(
            f'/api/v1/quizzes/{self.quiz.id}/attempt/',
            data=json.dumps({'answers': [
                {'question_id': self.q_single.id, 'selected': 'C'},
                {'question_id': self.q_multi.id, 'selected': 'DBA'},  # 乱序多选，应判对
                {'question_id': self.q_tf.id, 'selected': 'B'},       # 判断题错
            ]}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['score'], 2)
        self.assertEqual(resp.data['total'], 3)
        details = {d['question_id']: d for d in resp.data['answers_detail']}
        self.assertTrue(details[self.q_single.id]['is_right'])
        self.assertTrue(details[self.q_multi.id]['is_right'])
        self.assertFalse(details[self.q_tf.id]['is_right'])
        self.assertEqual(details[self.q_multi.id]['question_type'], 'multiple')
        self.assertEqual(details[self.q_tf.id]['question_type'], 'true_false')
        # 错题仅收录判断题
        self.assertEqual(WrongQuestion.objects.filter(user=self.user).count(), 1)
        self.assertEqual(WrongQuestion.objects.first().question_id, self.q_tf.id)
        # 掌握度已由三道题的作答更新
        self.assertNotEqual(UserKPMastery.objects.get(user=self.user, kp=self.kp).p_mastery, 0.30)

    def test_question_types_exposed_in_questions_and_review(self):
        q_resp = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/')
        self.assertEqual(q_resp.status_code, 200)
        types = {q['id']: q['question_type'] for q in q_resp.data}
        self.assertEqual(types[self.q_multi.id], 'multiple')
        self.assertEqual(types[self.q_tf.id], 'true_false')

        r_resp = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/review/')
        self.assertEqual(r_resp.status_code, 200)
        r_types = {q['id']: q['question_type'] for q in r_resp.data['questions']}
        self.assertEqual(r_types[self.q_multi.id], 'multiple')

    def test_adaptive_copies_question_type_with_shuffled_options(self):
        resp = self.client.post('/api/v1/quizzes/adaptive/', {'count': 10})
        self.assertEqual(resp.status_code, 200)
        copied = [q for q in resp.data['questions'] if q['stem'] == self.q_multi.stem]
        self.assertEqual(len(copied), 1)
        self.assertEqual(copied[0]['question_type'], 'multiple')
        self.assertEqual(sorted(copied[0]['options']), sorted(self.q_multi.options))
        idxs = [copied[0]['options'].index(opt) for opt in ('FCFS 非抢占', '时间片小开销大', 'SJF 需预知长度')]
        self.assertEqual(set(copied[0]['answer']), {chr(65 + i) for i in idxs})

    def test_wrong_repractice_and_review_practice_keep_type(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.q_tf, quiz=self.quiz, user_answer='B'
        )
        resp = self.client.post('/api/v1/wrong-questions/re-practice/', {'limit': 5})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['questions'][0]['question_type'], 'true_false')

        from django.utils import timezone
        ReviewSchedule.objects.create(
            user=self.user, question=self.q_multi, kp=self.kp,
            due_at=timezone.now() - timezone.timedelta(days=1)
        )
        resp2 = self.client.post('/api/v1/learning/review/practice/', {'count': 10})
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.data['questions'][0]['question_type'], 'multiple')

    def test_export_csv_and_wrong_list_include_question_type(self):
        csv_resp = self.client.get('/api/v1/io/export/')
        self.assertEqual(csv_resp.status_code, 200)
        content = csv_resp.content.decode('utf-8-sig')
        self.assertIn('题型', content.splitlines()[0])
        self.assertIn('多选题', content)

        WrongQuestion.objects.create(
            user=self.user, question=self.q_multi, quiz=self.quiz, user_answer='AB'
        )
        wrong_resp = self.client.get('/api/v1/wrong-questions/list/')
        self.assertEqual(wrong_resp.status_code, 200)
        rows = wrong_resp.data.get('results', wrong_resp.data)
        self.assertEqual(rows[0]['question_type'], 'multiple')
