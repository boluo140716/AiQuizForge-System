"""知识追踪与统计 P2 回归：导出字段同步、掌握度分页、复习到期单次查询、曲线稳定排序。"""
import json
from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from notes.models import (
    KnowledgePoint, Note, Notebook, Question, Quiz, QuizAttempt,
    ReviewSchedule, UserKPMastery, WrongQuestion,
)
from notes.tests import BaseAPITestCase


class TrackingP2Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name="P2笔记本", user=self.user)
        self.note = Note.objects.create(
            title="P2笔记", content_md="# P2", content_plain="足够长的笔记内容。" * 3,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status="completed", question_count=2,
            is_practice=True, question_types=["single", "multiple"],
            question_type_plan=["single", "multiple"],
            adaptive_strategy={"focus": "weak", "count": 2},
        )
        self.q1 = Question.objects.create(
            quiz=self.quiz, stem="P2 题一", options=["甲", "乙", "丙", "丁"],
            answer="A", explanation="解析一",
        )
        self.q2 = Question.objects.create(
            quiz=self.quiz, stem="P2 题二", options=["甲", "乙", "丙", "丁"],
            answer="B", explanation="解析二",
        )
        self.kp1 = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb, name="P2知识点一"
        )
        self.kp2 = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb, name="P2知识点二"
        )
        self.kp3 = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb, name="P2知识点三"
        )
        UserKPMastery.objects.create(
            user=self.user, kp=self.kp1, p_mastery=0.9, attempts=10, correct=9,
            p_init=0.30, p_transit=0.15, p_slip=0.10, p_guess=0.25,
        )
        UserKPMastery.objects.create(
            user=self.user, kp=self.kp2, p_mastery=0.5, attempts=2, correct=1,
        )
        UserKPMastery.objects.create(
            user=self.user, kp=self.kp3, p_mastery=0.2, attempts=1, correct=0,
        )
        self.attempt = QuizAttempt.objects.create(
            quiz=self.quiz, user=self.user, score=1, total=2, correct_rate=0.5,
            answers_detail=[{"question_id": self.q1.id, "selected": "A", "is_right": True}],
            breakdown={"unanswered": 0, "partial": 1},
            mastery_changes=[{"kp_id": self.kp1.id, "before": 0.85, "after": 0.9}],
            duration_seconds=42,
        )
        WrongQuestion.objects.create(
            user=self.user, question=self.q2, quiz=self.quiz,
            user_answer="A", wrong_count=2,
        )
        self.review = ReviewSchedule.objects.create(
            user=self.user, question=self.q1, kp=self.kp1,
            due_at=timezone.now() - timedelta(days=1),
            last_reviewed_at=timezone.now() - timedelta(days=2),
            interval_days=1, ease_factor=2.4, repetitions=1,
        )

    def test_export_v2_includes_all_new_fields(self):
        resp = self.client.get('/api/v1/learning/export/')
        self.assertEqual(resp.status_code, 200)
        data = json.loads(b''.join(resp.streaming_content).decode('utf-8'))
        self.assertEqual(data['export_version'], 3)

        q = data['quizzes'][0]
        self.assertTrue(q['is_practice'])
        self.assertEqual(q['question_types'], ["single", "multiple"])
        self.assertEqual(q['question_type_plan'], ["single", "multiple"])
        self.assertEqual(q['adaptive_strategy'], {"focus": "weak", "count": 2})

        a = data['attempts'][0]
        self.assertEqual(a['duration_seconds'], 42)
        self.assertEqual(a['breakdown'], {"unanswered": 0, "partial": 1})
        self.assertEqual(a['mastery_changes'][0]['kp_id'], self.kp1.id)
        self.assertIn('T', a['completed_at'])

        m = next(x for x in data['mastery'] if x['kp'] == 'P2知识点一')
        self.assertEqual(m['p_init'], 0.30)
        self.assertEqual(m['p_transit'], 0.15)
        self.assertEqual(m['p_slip'], 0.10)
        self.assertEqual(m['p_guess'], 0.25)
        self.assertEqual(m['confidence'], 0.6667)
        self.assertIn('T', m['updated_at'])

        r = data['review_schedule'][0]
        self.assertEqual(r['kp'], 'P2知识点一')
        self.assertIsNotNone(r['last_reviewed_at'])
        w = data['wrong_questions'][0]
        self.assertEqual(w['user_answer'], 'A')
        self.assertEqual(w['wrong_count'], 2)

    def test_mastery_optional_pagination_and_validation(self):
        # 不传分页参数仍返回全量，兼容前端图表与旧调用
        full = self.client.get('/api/v1/learning/mastery/')
        self.assertEqual(full.status_code, 200)
        self.assertEqual(len(full.data['mastery']), 3)

        p1 = self.client.get('/api/v1/learning/mastery/?page=1&page_size=1')
        self.assertEqual(p1.status_code, 200)
        self.assertEqual(p1.data['count'], 3)
        self.assertEqual(p1.data['page'], 1)
        self.assertEqual(p1.data['page_size'], 1)
        self.assertEqual(p1.data['total_pages'], 3)
        self.assertEqual(len(p1.data['mastery']), 1)
        self.assertEqual(p1.data['mastery'][0]['kp_name'], 'P2知识点一')

        p2 = self.client.get('/api/v1/learning/mastery/?page=2&page_size=1')
        self.assertEqual(p2.data['mastery'][0]['kp_name'], 'P2知识点二')
        p3 = self.client.get('/api/v1/learning/mastery/?page=3&page_size=1')
        self.assertEqual(p3.data['mastery'][0]['kp_name'], 'P2知识点三')

        for bad in ('?page=0', '?page_size=0', '?page_size=101', '?page=abc', '?page_size=1.5'):
            self.assertEqual(self.client.get('/api/v1/learning/mastery/' + bad).status_code, 400)

    def test_review_due_window_count_single_query(self):
        # 造 52 条到期排程，验证总数准确且只查一次 review_schedule
        extra = [
            Question.objects.create(
                quiz=self.quiz, stem=f"批量复习题 {i}",
                options=["甲", "乙", "丙", "丁"], answer="A",
            ) for i in range(52)
        ]
        ReviewSchedule.objects.bulk_create([
            ReviewSchedule(
                user=self.user, question=q,
                due_at=timezone.now() - timedelta(days=1),
            ) for q in extra
        ])
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get('/api/v1/learning/review/due/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['due_count'], 53)
        self.assertEqual(len(resp.data['items']), 50)
        review_sql = [q['sql'] for q in ctx.captured_queries if 'review_schedule' in q['sql']]
        self.assertEqual(len(review_sql), 1)
        self.assertIn('OVER ()', review_sql[0].upper())
        # 同到期时间按 id 升序稳定
        ids = [item['schedule_id'] for item in resp.data['items']]
        self.assertEqual(ids, sorted(ids))

    def test_curve_ties_ordered_by_id_desc(self):
        second = QuizAttempt.objects.create(
            quiz=self.quiz, user=self.user, score=2, total=2, correct_rate=1.0,
            answers_detail=[],
        )
        fixed_time = timezone.now() - timedelta(days=3)
        QuizAttempt.objects.filter(pk__in=[self.attempt.pk, second.pk]).update(
            completed_at=fixed_time
        )
        # 视图先按 -completed_at,-id 取最近 100 条再 reverse 成时间升序，
        # 同毫秒时按 id 升序（先发生者在前），顺序确定不抖动
        resp = self.client.get('/api/v1/learning/curve/?include_practice=1')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data['curve']), 2)
        self.assertEqual(resp.data['curve'][0]['correct_rate_pct'], 50.0)
        self.assertEqual(resp.data['curve'][1]['correct_rate_pct'], 100.0)
