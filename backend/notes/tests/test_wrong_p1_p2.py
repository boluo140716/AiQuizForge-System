"""复习与错题 P1/P2 修复回归：全量统计、重练幂等、到期筛选与未答卷复用、SM-2 质量分与日切、批量移除。"""
from datetime import datetime, time, timedelta

from django.utils import timezone

from notes.models import (
    KnowledgePoint, Note, Notebook, Question, QuestionKnowledgePoint,
    Quiz, QuizAttempt, ReviewSchedule, WrongQuestion,
)
from notes.tests import BaseAPITestCase


class WrongReviewP1P2Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb1 = Notebook.objects.create(name="错题本A", user=self.user)
        self.nb2 = Notebook.objects.create(name="错题本B", user=self.user)
        self.note1 = Note.objects.create(
            title="笔记A", content_md="# A",
            notebook=self.nb1, user=self.user, tags=["高频"],
        )
        self.note2 = Note.objects.create(
            title="笔记B", content_md="# B",
            notebook=self.nb2, user=self.user, tags=["低频"],
        )
        self.quiz1 = Quiz.objects.create(
            note=self.note1, user=self.user, status="completed", question_count=1
        )
        self.quiz2 = Quiz.objects.create(
            note=self.note2, user=self.user, status="completed", question_count=1
        )
        self.kp = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb1, name="死锁条件"
        )

    def _add_question(self, quiz, stem, answer="A", question_type="single", kp=None):
        q = Question.objects.create(
            quiz=quiz, stem=stem, options=["甲", "乙", "丙", "丁"],
            answer=answer, explanation=f"{stem} 的解析",
            question_type=question_type,
        )
        if kp:
            QuestionKnowledgePoint.objects.create(question=q, kp=kp, weight=1.0)
        return q

    def _add_wrong(self, q, quiz, count=1, user_answer="B"):
        return WrongQuestion.objects.create(
            user=self.user, question=q, quiz=quiz,
            user_answer=user_answer, wrong_count=count,
        )

    def test_wrong_stats_full_and_filtered(self):
        """分页时统计仍为当前筛选条件下的全量值。"""
        q1 = self._add_question(self.quiz1, "错题一")
        q2 = self._add_question(self.quiz1, "错题二")
        q3 = self._add_question(self.quiz2, "错题三")
        self._add_wrong(q1, self.quiz1, count=5)
        self._add_wrong(q2, self.quiz1, count=2)
        self._add_wrong(q3, self.quiz2, count=1)

        resp = self.client.get('/api/v1/wrong-questions/list/?page=1&page_size=1')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data['results']), 1)
        self.assertEqual(resp.data['stats'], {
            'total': 3, 'quiz_count': 2, 'notebook_count': 2, 'max_wrong_count': 5,
        })
        self.assertEqual(len(resp.data['quiz_options']), 2)

        tagged = self.client.get('/api/v1/wrong-questions/list/?tag=高频')
        self.assertEqual(tagged.data['stats']['total'], 2)
        self.assertEqual(tagged.data['stats']['quiz_count'], 1)

        bad = self.client.get('/api/v1/wrong-questions/list/?notebook_id=abc')
        self.assertEqual(bad.status_code, 400)

    def test_serializer_exposes_explanation_kp_and_next_review(self):
        """错题列表补齐解析、知识点、下次复习时间与全量测验选项。"""
        q = self._add_question(self.quiz1, "带解析错题", kp=self.kp)
        self._add_wrong(q, self.quiz1)
        ReviewSchedule.objects.create(
            user=self.user, question=q, due_at=timezone.now() + timedelta(days=3)
        )
        resp = self.client.get('/api/v1/wrong-questions/list/')
        self.assertEqual(resp.status_code, 200)
        item = resp.data['results'][0]
        self.assertEqual(item['question_explanation'], "带解析错题 的解析")
        self.assertEqual(item['knowledge_points'], ["死锁条件"])
        self.assertIsNotNone(item['next_review_at'])
        self.assertEqual(len(resp.data['quiz_options']), 1)

    def test_repractice_strict_limit_idempotency_and_order(self):
        """重练 limit 严格校验、幂等复用、按错误次数优先并返回 origin_id。"""
        q1 = self._add_question(self.quiz1, "高频错题")
        q2 = self._add_question(self.quiz1, "低频错题")
        self._add_wrong(q1, self.quiz1, count=6)
        self._add_wrong(q2, self.quiz1, count=1)

        for raw in (0, 51, 'abc', True):
            resp = self.client.post(
                '/api/v1/wrong-questions/re-practice/',
                {'limit': raw}, format='json',
            )
            self.assertEqual(resp.status_code, 400, f'limit={raw}')

        headers = {'HTTP_IDEMPOTENCY_KEY': 'wrong-key-1'}
        first = self.client.post(
            '/api/v1/wrong-questions/re-practice/',
            {'limit': 5}, format='json', **headers,
        )
        second = self.client.post(
            '/api/v1/wrong-questions/re-practice/',
            {'limit': 5}, format='json', **headers,
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data['practice_quiz_id'], second.data['practice_quiz_id'])
        self.assertTrue(second.data.get('duplicated'))
        self.assertEqual(Quiz.objects.filter(is_practice=True).count(), 1)

        qs = first.data['questions']
        self.assertEqual([x['stem'] for x in qs], ['高频错题', '低频错题'])
        self.assertEqual(qs[0]['origin_id'], q1.id)

    def test_review_due_scope_and_source_fields(self):
        """到期复习支持笔记本筛选、返回知识点/来源/批次信息，非法参数 400。"""
        q1 = self._add_question(self.quiz1, "复习A", kp=self.kp)
        q2 = self._add_question(self.quiz2, "复习B")
        ReviewSchedule.objects.create(
            user=self.user, question=q1, due_at=timezone.now() - timedelta(days=1),
            lapses=2, interval_days=1,
        )
        ReviewSchedule.objects.create(
            user=self.user, question=q2, due_at=timezone.now() - timedelta(days=2),
        )
        resp = self.client.get('/api/v1/learning/review/due/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['due_count'], 2)
        self.assertEqual(resp.data['returned_count'], 2)
        self.assertFalse(resp.data['has_more'])
        self.assertEqual(resp.data['items'][0]['stem'], "复习A")  # lapses 优先
        self.assertEqual(resp.data['items'][0]['kp_name'], "死锁条件")
        self.assertEqual(resp.data['items'][0]['notebook_name'], "错题本A")
        self.assertEqual(resp.data['items'][0]['question_type'], "single")
        self.assertEqual(resp.data['items'][0]['lapses'], 2)

        scoped = self.client.get(f'/api/v1/learning/review/due/?notebook_id={self.nb2.id}')
        self.assertEqual(scoped.data['due_count'], 1)
        self.assertEqual(scoped.data['items'][0]['stem'], "复习B")
        self.assertEqual(
            self.client.get('/api/v1/learning/review/due/?notebook_id=abc').status_code, 400
        )

    def test_review_practice_resumes_pending_and_lapses_priority(self):
        """未作答复习卷复用，答完后生成新卷；提取按遗忘次数优先。"""
        q1 = self._add_question(self.quiz1, "高遗忘复习题")
        q2 = self._add_question(self.quiz1, "低遗忘复习题")
        ReviewSchedule.objects.create(
            user=self.user, question=q1, due_at=timezone.now() - timedelta(days=3),
            lapses=3,
        )
        ReviewSchedule.objects.create(
            user=self.user, question=q2, due_at=timezone.now() - timedelta(days=1),
            lapses=0,
        )
        q3 = self._add_question(self.quiz1, "下一批复习题")
        ReviewSchedule.objects.create(
            user=self.user, question=q3, due_at=timezone.now() - timedelta(days=1),
            lapses=0,
        )
        first = self.client.post(
            '/api/v1/learning/review/practice/',
            {'count': 2}, format='json',
            HTTP_IDEMPOTENCY_KEY='review-key-1',
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(len(first.data['questions']), 2)
        self.assertEqual(first.data['questions'][0]['stem'], "高遗忘复习题")
        quiz_id = first.data['practice_quiz_id']

        # 新幂等键重复点击，恢复未作答的同一份复习卷
        resumed = self.client.post(
            '/api/v1/learning/review/practice/',
            {'count': 2}, format='json',
            HTTP_IDEMPOTENCY_KEY='review-key-2',
        )
        self.assertEqual(resumed.status_code, 200)
        self.assertTrue(resumed.data.get('resumed'))
        self.assertEqual(resumed.data['practice_quiz_id'], quiz_id)
        self.assertEqual(Quiz.objects.filter(is_practice=True).count(), 1)

        # 提交后不再复用，下一次生成新卷
        copies = list(Question.objects.filter(quiz_id=quiz_id))
        self.client.post(
            f'/api/v1/quizzes/{quiz_id}/attempt/',
            {'answers': [
                {'question_id': c.id, 'selected': c.answer} for c in copies
            ]}, format='json',
        )
        next_round = self.client.post(
            '/api/v1/learning/review/practice/',
            {'count': 2}, format='json',
            HTTP_IDEMPOTENCY_KEY='review-key-3',
        )
        self.assertEqual(next_round.status_code, 200)
        self.assertNotEqual(next_round.data['practice_quiz_id'], quiz_id)
        self.assertEqual([x['stem'] for x in next_round.data['questions']], ["下一批复习题"])

    def test_review_practice_notebook_scope(self):
        """复习组卷按笔记本筛选。"""
        q1 = self._add_question(self.quiz1, "复习A")
        q2 = self._add_question(self.quiz2, "复习B")
        for q in (q1, q2):
            ReviewSchedule.objects.create(
                user=self.user, question=q, due_at=timezone.now() - timedelta(days=1),
            )
        resp = self.client.post(
            '/api/v1/learning/review/practice/',
            {'count': 10, 'notebook_id': self.nb1.id}, format='json',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([x['stem'] for x in resp.data['questions']], ["复习A"])
        self.assertEqual(
            self.client.post(
                '/api/v1/learning/review/practice/',
                {'count': 10, 'notebook_id': 'bad'}, format='json',
            ).status_code,
            400,
        )

    def test_sm2_quality_by_error_type_and_local_day_cut(self):
        """错因派生 SM-2 质量分（EF 降幅不同），due_at 按本地日切到 00:00。"""
        q_single = self._add_question(self.quiz1, "单选错答")
        q_multi = self._add_question(
            self.quiz1, "多选漏选", answer="AB", question_type="multiple"
        )
        self.client.post(
            f'/api/v1/quizzes/{self.quiz1.id}/attempt/',
            {'answers': [
                {'question_id': q_single.id, 'selected': 'B'},   # q=1
                {'question_id': q_multi.id, 'selected': 'A'},    # q=2（漏选）
            ]}, format='json',
        )
        single_s = ReviewSchedule.objects.get(user=self.user, question=q_single)
        multi_s = ReviewSchedule.objects.get(user=self.user, question=q_multi)
        self.assertLess(single_s.ease_factor, multi_s.ease_factor)
        self.assertAlmostEqual(single_s.ease_factor, 1.96, places=2)
        self.assertAlmostEqual(multi_s.ease_factor, 2.18, places=2)
        self.assertEqual(single_s.repetitions, 0)
        self.assertEqual(single_s.lapses, 1)

        expected_due = timezone.make_aware(
            datetime.combine(
                timezone.localdate() + timedelta(days=1), time(0, 0)
            ),
            timezone.get_current_timezone(),
        )
        self.assertEqual(single_s.due_at, expected_due)
        local_due = timezone.localtime(single_s.due_at)
        self.assertEqual(local_due.hour, 0)
        self.assertEqual(local_due.minute, 0)

    def test_remove_drop_schedule_and_bulk_remove(self):
        """单条与批量移除支持可选清理复习排程，非法 ids 返回 400。"""
        q1 = self._add_question(self.quiz1, "错题一")
        q2 = self._add_question(self.quiz1, "错题二")
        q3 = self._add_question(self.quiz1, "错题三")
        w1 = self._add_wrong(q1, self.quiz1)
        w2 = self._add_wrong(q2, self.quiz1)
        w3 = self._add_wrong(q3, self.quiz1)
        for q in (q1, q2, q3):
            ReviewSchedule.objects.create(
                user=self.user, question=q, due_at=timezone.now() + timedelta(days=2)
            )

        # 默认仅移除错题，保留复习排程
        resp = self.client.delete(f'/api/v1/wrong-questions/{w1.id}/remove/')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.data['schedule_dropped'])
        self.assertTrue(ReviewSchedule.objects.filter(user=self.user, question=q1).exists())

        # 显式清理排程
        resp = self.client.delete(f'/api/v1/wrong-questions/{w2.id}/remove/?drop_schedule=1')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data['schedule_dropped'])
        self.assertFalse(ReviewSchedule.objects.filter(user=self.user, question=q2).exists())

        self.assertEqual(
            self.client.post(
                '/api/v1/wrong-questions/bulk-remove/', {'ids': []}, format='json'
            ).status_code,
            400,
        )
        bulk = self.client.post(
            '/api/v1/wrong-questions/bulk-remove/',
            {'ids': [w3.id], 'drop_schedule': True}, format='json',
        )
        self.assertEqual(bulk.status_code, 200)
        self.assertEqual(bulk.data['removed'], 1)
        self.assertEqual(WrongQuestion.objects.filter(user=self.user).count(), 0)
        self.assertFalse(ReviewSchedule.objects.filter(user=self.user, question=q3).exists())
