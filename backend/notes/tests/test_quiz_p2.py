from unittest.mock import patch

from notes.tests import BaseAPITestCase
from notes.models import Notebook, Note, Quiz, Question, WrongQuestion
from notes.serializers import plan_from_counts


class QuizP2Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='操作系统', user=self.user)
        self.note = Note.objects.create(
            title='调度算法',
            content_md='# 调度\n进程调度算法包括先来先服务、时间片轮转等。',
            content_plain='进程调度算法包括先来先服务、时间片轮转、多级反馈队列等，用于分配 CPU 资源。' * 3,
            notebook=self.nb,
            user=self.user,
        )

    # ===== 自定义题型分配 =====
    @patch('notes.task.generate_quiz.delay')
    def test_generate_accepts_type_counts_and_stores_plan(self, mock_delay):
        mock_delay.return_value.id = 'task-p2'
        resp = self.client.post(
            f'/api/v1/quizzes/generate/{self.note.id}/',
            {
                'question_count': 4,
                'question_type_counts': {'single': 2, 'multiple': 1, 'true_false': 1},
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 202, resp.data)
        quiz = Quiz.objects.get(id=resp.data['quiz_id'])
        self.assertEqual(quiz.question_type_plan, ['single', 'multiple', 'true_false', 'single'])
        self.assertEqual(quiz.question_types, ['single', 'multiple', 'true_false'])

    def test_type_counts_sum_must_equal_question_count(self):
        resp = self.client.post(
            f'/api/v1/quizzes/generate/{self.note.id}/',
            {
                'question_count': 5,
                'question_type_counts': {'single': 2, 'multiple': 1},
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn('question_type_counts', resp.data)

    def test_type_counts_reject_unknown_type(self):
        resp = self.client.post(
            f'/api/v1/quizzes/generate/{self.note.id}/',
            {
                'question_count': 2,
                'question_type_counts': {'single': 1, 'essay': 1},
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn('question_type_counts', resp.data)

    @patch('notes.task.generate_quiz.delay')
    def test_without_counts_stores_round_robin_plan(self, mock_delay):
        mock_delay.return_value.id = 'task-p2b'
        resp = self.client.post(
            f'/api/v1/quizzes/generate/{self.note.id}/',
            {'question_count': 5, 'question_types': ['single', 'multiple']},
            format='json',
        )
        self.assertEqual(resp.status_code, 202, resp.data)
        quiz = Quiz.objects.get(id=resp.data['quiz_id'])
        self.assertEqual(
            quiz.question_type_plan,
            ['single', 'multiple', 'single', 'multiple', 'single'],
        )

    def test_plan_from_counts_alternates_and_keeps_counts(self):
        plan = plan_from_counts({'single': 3, 'multiple': 2, 'true_false': 1})
        self.assertEqual(plan, ['single', 'multiple', 'true_false', 'single', 'multiple', 'single'])
        self.assertEqual(plan.count('single'), 3)
        self.assertEqual(plan.count('multiple'), 2)
        self.assertEqual(plan.count('true_false'), 1)

    # ===== 任务透传逐题题型计划与进度 ID =====
    def test_task_passes_type_plan_and_progress_quiz_id(self):
        from notes.task import generate_quiz

        quiz = Quiz.objects.create(
            note=self.note, user=self.user, question_count=2, status='processing',
            question_types=['single', 'multiple'],
            question_type_plan=['single', 'multiple'],
        )
        seen = {}

        def fake_call(url, payload, headers):
            seen.update(payload)
            return {'questions': [
                {
                    'stem': '进程调度中时间片轮转属于哪类调度？',
                    'options': ['先入先出', '时间片轮转', '优先级', '多级反馈'],
                    'answer': 'A',
                    'explanation': '时间片轮转按时间片分配 CPU，属于抢占式调度。',
                    'question_type': 'single',
                },
                {
                    'stem': '以下哪些属于进程调度算法？',
                    'options': ['先来先服务', '时间片轮转', '冒泡排序', '优先级调度'],
                    'answer': 'ABD',
                    'explanation': '先来先服务、时间片轮转、优先级调度都是调度算法。',
                    'question_type': 'multiple',
                },
            ]}

        with patch('notes.kp.extract_and_store_kps', return_value=0), \
                patch('notes.task._call_ai_service_sync', side_effect=fake_call):
            generate_quiz.apply(args=[quiz.id]).get()

        self.assertEqual(seen.get('type_plan'), ['single', 'multiple'])
        self.assertEqual(seen.get('progress_quiz_id'), quiz.id)
        quiz.refresh_from_db()
        self.assertEqual(quiz.status, 'completed')
        self.assertEqual(quiz.question_count, 2)
        self.assertEqual(quiz.progress.get('stage'), 'done')
        self.assertEqual(quiz.progress.get('done'), 2)
        self.assertEqual(quiz.progress.get('total'), 2)

    # ===== 未答完也可提交：空作答按答错计分 =====
    def test_attempt_allows_blank_selected_counted_as_wrong(self):
        quiz = Quiz.objects.create(
            note=self.note, user=self.user, status='completed', question_count=2
        )
        q1 = Question.objects.create(
            quiz=quiz, stem='1+1=?', options=['A: 1', 'B: 2', 'C: 3', 'D: 4'],
            answer='B', explanation='基础加法',
        )
        q2 = Question.objects.create(
            quiz=quiz, stem='2+2=?', options=['A: 1', 'B: 2', 'C: 3', 'D: 4'],
            answer='D', explanation='基础加法',
        )
        resp = self.client.post(
            f'/api/v1/quizzes/{quiz.id}/attempt/',
            {'answers': [
                {'question_id': q1.id, 'selected': 'B'},
                {'question_id': q2.id, 'selected': ''},
            ]},
            format='json',
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['score'], 1)
        self.assertEqual(resp.data['total'], 2)
        details = {d['question_id']: d for d in resp.data['answers_detail']}
        self.assertEqual(len(details), 2)
        self.assertFalse(details[q2.id]['is_right'])
        self.assertEqual(details[q2.id]['selected'], '')
        wrong = WrongQuestion.objects.get(user=self.user, question=q2)
        self.assertEqual(wrong.user_answer, '')

    def test_adaptive_throttle_scope_configured(self):
        from django.conf import settings
        from config.throttles import AdaptiveQuizRateThrottle
        self.assertEqual(AdaptiveQuizRateThrottle.scope, 'adaptive_quiz')
        self.assertIn('adaptive_quiz', settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'])
