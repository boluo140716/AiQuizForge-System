from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from notes.tests import BaseAPITestCase
from notes.models import (
    Notebook, Note, Quiz, Question, FailedTask, KnowledgePoint, NoteKnowledgePoint,
)
from notes.task import generate_quiz, _sanitize_question


def _q(stem):
    return {
        'stem': stem,
        'options': ['先入先出调度', '时间片轮转调度', '优先级调度', '多级反馈队列'],
        'answer': 'A',
        'explanation': '这是解析内容，足够长。',
        'question_type': 'single',
        'kp': '进程调度算法',
    }


class QuizP1Base(BaseAPITestCase):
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
        self.kp = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb, name='进程调度算法', description='调度'
        )
        NoteKnowledgePoint.objects.create(note=self.note, kp=self.kp)

    def _make_quiz(self, status='processing', count=2, **extra):
        return Quiz.objects.create(
            note=self.note, user=self.user, question_count=count,
            status=status, question_types=['single'], **extra
        )

    def _add_question(self, quiz, stem='进程调度算法中哪种属于非抢占式？'):
        return Question.objects.create(
            quiz=quiz, stem=stem,
            options=['先入先出调度', '时间片轮转调度', '优先级调度', '多级反馈队列'],
            answer='A', explanation='解析内容', question_type='single',
        )


class ConcurrentGenerateTests(QuizP1Base):
    @patch('notes.task.generate_quiz.delay')
    def test_same_note_processing_quiz_reused(self, mock_delay):
        mock_delay.return_value.id = 'task-1'
        r1 = self.client.post(f'/api/v1/quizzes/generate/{self.note.id}/', {'question_count': 3})
        r2 = self.client.post(f'/api/v1/quizzes/generate/{self.note.id}/', {'question_count': 3})
        self.assertEqual(r1.status_code, 202)
        self.assertEqual(r2.status_code, 202)
        self.assertEqual(r1.data['quiz_id'], r2.data['quiz_id'])
        self.assertTrue(r2.data.get('reused'))
        mock_delay.assert_called_once()
        self.assertEqual(Quiz.objects.filter(note=self.note, status='processing').count(), 1)

    @patch('notes.task.generate_quiz.delay')
    def test_stale_processing_quiz_does_not_block_new_generation(self, mock_delay):
        mock_delay.return_value.id = 'task-2'
        stale = self._make_quiz()
        old = timezone.now() - timedelta(minutes=30)
        Quiz.objects.filter(id=stale.id).update(heartbeat_at=old, created_at=old)
        r = self.client.post(f'/api/v1/quizzes/generate/{self.note.id}/', {'question_count': 3})
        self.assertEqual(r.status_code, 202)
        self.assertNotEqual(r.data['quiz_id'], stale.id)
        self.assertFalse(r.data.get('reused', False))


class RetryTests(QuizP1Base):
    @patch('notes.task.generate_quiz.delay')
    def test_retry_failed_quiz_requeues_and_marks_failed_task(self, mock_delay):
        mock_delay.return_value.id = 'task-retry'
        quiz = self._make_quiz(status='failed', error_message='AI服务响应超时')
        quiz.celery_task_id = 'old-task'
        quiz.save(update_fields=['celery_task_id'])
        ft = FailedTask.objects.create(
            task_name='notes.task.generate_quiz', task_id='old-task',
            args=[quiz.id], error='timeout', status='pending',
        )
        r = self.client.post(f'/api/v1/quizzes/{quiz.id}/retry/')
        self.assertEqual(r.status_code, 202)
        quiz.refresh_from_db()
        ft.refresh_from_db()
        self.assertEqual(quiz.status, 'processing')
        self.assertFalse(quiz.error_message)
        self.assertEqual(ft.status, 'replayed')
        self.assertEqual(mock_delay.call_args[0][0], quiz.id)

        # 状态已不是 failed：不能重复重试
        r2 = self.client.post(f'/api/v1/quizzes/{quiz.id}/retry/')
        self.assertEqual(r2.status_code, 400)

    @patch('notes.task.generate_quiz.delay')
    def test_retry_rejects_completed_other_user_and_deleted_note(self, mock_delay):
        mock_delay.return_value.id = 'x'
        completed = self._make_quiz(status='completed')
        self.assertEqual(
            self.client.post(f'/api/v1/quizzes/{completed.id}/retry/').status_code, 400
        )

        failed = self._make_quiz(status='failed')
        self.note.is_deleted = True
        self.note.save(update_fields=['is_deleted'])
        self.assertEqual(
            self.client.post(f'/api/v1/quizzes/{failed.id}/retry/').status_code, 400
        )
        self.note.is_deleted = False
        self.note.save(update_fields=['is_deleted'])

        other = Quiz.objects.create(
            note=self.note, user=self.other_user, question_count=2, status='failed'
        )
        self.assertEqual(
            self.client.post(f'/api/v1/quizzes/{other.id}/retry/').status_code, 404
        )


class QuestionManageTests(QuizP1Base):
    def test_manage_returns_answers_and_update_question(self):
        quiz = self._make_quiz(status='completed')
        q = self._add_question(quiz)
        r = self.client.get(f'/api/v1/quizzes/{quiz.id}/manage-questions/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data[0]['answer'], 'A')
        self.assertIn('explanation', r.data[0])

        payload = {
            'stem': '修正后的题干内容是什么？',
            'options': ['选项甲', '选项乙', '选项丙', '选项丁'],
            'answer': 'C',
            'explanation': '修正后的解析',
            'question_type': 'single',
        }
        r = self.client.patch(f'/api/v1/quizzes/{quiz.id}/questions/{q.id}/', payload, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        q.refresh_from_db()
        self.assertEqual(q.stem, '修正后的题干内容是什么？')
        self.assertEqual(q.answer, 'C')
        self.assertEqual(q.options, ['选项甲', '选项乙', '选项丙', '选项丁'])

        # 多选答案排序归一化
        r = self.client.patch(
            f'/api/v1/quizzes/{quiz.id}/questions/{q.id}/',
            {'question_type': 'multiple', 'answer': 'dba'}, format='json'
        )
        self.assertEqual(r.status_code, 200, r.data)
        q.refresh_from_db()
        self.assertEqual(q.answer, 'ABD')

        # 非法答案 / 选项数不符 → 400
        r = self.client.patch(
            f'/api/v1/quizzes/{quiz.id}/questions/{q.id}/', {'answer': 'E'}, format='json'
        )
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(
            f'/api/v1/quizzes/{quiz.id}/questions/{q.id}/', {'options': ['只有两个', '选项']}, format='json'
        )
        self.assertEqual(r.status_code, 400)
        q.refresh_from_db()
        self.assertEqual(q.answer, 'ABD')

    def test_update_and_delete_question_ownership(self):
        from rest_framework.test import APIClient
        quiz = self._make_quiz(status='completed')
        q = self._add_question(quiz)
        # 其他用户用自己的 token 访问，应 404
        other_client = APIClient()
        login = self.client.post('/api/v1/auth/login/', {'username': 'otheruser', 'password': 'otherpass123'})
        other_client.credentials(HTTP_AUTHORIZATION='Bearer ' + login.data['access'])
        self.assertEqual(
            other_client.patch(
                f'/api/v1/quizzes/{quiz.id}/questions/{q.id}/', {'answer': 'B'}, format='json'
            ).status_code, 404
        )
        self.assertEqual(
            other_client.delete(f'/api/v1/quizzes/{quiz.id}/questions/{q.id}/').status_code, 404
        )

    def test_delete_question_updates_count_and_protects_last(self):
        quiz = self._make_quiz(status='completed', count=2)
        q1 = self._add_question(quiz, '题目一的内容是什么？')
        q2 = self._add_question(quiz, '题目二的内容是什么？')
        r = self.client.delete(f'/api/v1/quizzes/{quiz.id}/questions/{q1.id}/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['question_count'], 1)
        quiz.refresh_from_db()
        self.assertEqual(quiz.question_count, 1)
        self.assertFalse(Question.objects.filter(id=q1.id).exists())

        r = self.client.delete(f'/api/v1/quizzes/{quiz.id}/questions/{q2.id}/')
        self.assertEqual(r.status_code, 400)
        self.assertTrue(Question.objects.filter(id=q2.id).exists())


class StatusPayloadTests(QuizP1Base):
    def test_status_and_list_include_progress_and_note_id(self):
        quiz = self._make_quiz(status='processing')
        quiz.progress = {'stage': 'generating', 'done': 0, 'total': 1, 'message': '正在生成'}
        quiz.save(update_fields=['progress'])

        r = self.client.get(f'/api/v1/quizzes/{quiz.id}/status/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['progress']['stage'], 'generating')
        self.assertEqual(r.data['note_id'], self.note.id)

        r = self.client.get('/api/v1/quizzes/')
        item = next(x for x in r.data if x['id'] == quiz.id)
        self.assertEqual(item['note_id'], self.note.id)
        self.assertEqual(item['progress']['stage'], 'generating')


class SaveStageValidationTests(QuizP1Base):
    def _run_task(self, quiz_id, questions):
        def fake_call(url, payload, headers):
            if url.endswith('/ai/generate-quiz'):
                return {'questions': questions}
            if url.endswith('/ai/assign-kp'):
                return {'labels': []}
            raise AssertionError(f'unexpected url {url}')

        with patch('notes.kp.extract_and_store_kps', return_value=0), \
                patch('notes.task._call_ai_service_sync', side_effect=fake_call):
            generate_quiz.apply(args=[quiz_id]).get()

    def test_invalid_questions_are_skipped_without_crashing(self):
        quiz = self._make_quiz(status='processing', count=4)
        self._run_task(quiz.id, [
            _q('这是一道结构合法的题目？'),
            {'stem': '缺少选项的题目？', 'answer': 'A'},
            {'stem': '答案非法的题目？', 'options': ['甲', '乙', '丙', '丁'], 'answer': 'Z',
             'question_type': 'single'},
            'not-a-dict',
        ])
        quiz.refresh_from_db()
        self.assertEqual(quiz.status, 'completed')
        self.assertEqual(quiz.question_count, 1)
        self.assertEqual(quiz.questions.count(), 1)

    def test_all_invalid_marks_failed_with_reason(self):
        quiz = self._make_quiz(status='processing', count=2)
        self._run_task(quiz.id, [{'stem': '短'}, {'stem': '题', 'options': []}])
        quiz.refresh_from_db()
        self.assertEqual(quiz.status, 'failed')
        self.assertIn('不合法', quiz.error_message)

    def test_sanitize_question_rules(self):
        good = _sanitize_question(_q('合法的题目内容？'))
        self.assertIsNotNone(good)
        self.assertEqual(good['answer'], 'A')
        self.assertIsNone(_sanitize_question(None))
        self.assertIsNone(_sanitize_question({'stem': '太短', 'options': ['a', 'b', 'c', 'd'], 'answer': 'A'}))
        bad_tf = _sanitize_question({
            'stem': '判断题题干内容足够？', 'options': ['正确', '错误'],
            'answer': 'AB', 'question_type': 'true_false',
        })
        self.assertIsNone(bad_tf)
