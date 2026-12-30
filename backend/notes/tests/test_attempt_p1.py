"""判分模块 P1 修复回归测试：BKT/SM-2 时序与参数、分项统计、练习卷隔离与清理。"""
from datetime import timedelta

from django.utils import timezone

from notes.tests import BaseAPITestCase
from notes.models import (
    Notebook, Note, Quiz, Question, QuizAttempt, WrongQuestion,
    ReviewSchedule, KnowledgePoint, QuestionKnowledgePoint, UserKPMastery,
)
from notes.mastery import update_mastery
from notes.adaptive import select_adaptive_questions
from notes.practice import prune_stale_practice_quizzes


class AttemptP1Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='数据库', user=self.user)
        self.note = Note.objects.create(
            title='事务', content_md='内容', content_plain='内容' * 20,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status='completed', question_count=1
        )
        self.q = Question.objects.create(
            quiz=self.quiz, stem='事务的 ACID 中 I 指什么？',
            options=['原子性', '一致性', '隔离性', '持久性'],
            answer='C', explanation='I 是 Isolation', question_type='single',
        )
        self.kp1 = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='隔离性')
        self.kp2 = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='一致性')
        QuestionKnowledgePoint.objects.create(question=self.q, kp=self.kp1, weight=2.0)
        QuestionKnowledgePoint.objects.create(question=self.q, kp=self.kp2, weight=1.0)

    def _submit(self, quiz, answers):
        return self.client.post(
            f'/api/v1/quizzes/{quiz.id}/attempt/',
            {'answers': answers}, format='json',
        )

    def _schedule(self, question=None):
        return ReviewSchedule.objects.create(
            user=self.user, question=question or self.q,
            ease_factor=2.5, interval_days=6, repetitions=2, lapses=0,
            due_at=timezone.now(),
        )

    def test_sm2_uses_pre_attempt_mastery_not_post_bkt(self):
        """SM-2 读答题前掌握度：p=0.30 时答对应缩短间隔，而非被 BKT 抬高后按标准间隔。"""
        UserKPMastery.objects.create(user=self.user, kp=self.kp1, p_mastery=0.30)
        UserKPMastery.objects.create(user=self.user, kp=self.kp2, p_mastery=0.30)
        self._schedule()
        r = self._submit(self.quiz, [{'question_id': self.q.id, 'selected': 'C'}])
        self.assertEqual(r.status_code, 200)
        # round(15 * 0.7) = 10；若误用 BKT 更新后的 p（约 0.65）则为 15
        self.assertEqual(ReviewSchedule.objects.get(user=self.user, question=self.q).interval_days, 10)
        self.assertGreater(UserKPMastery.objects.get(user=self.user, kp=self.kp1).p_mastery, 0.30)

    def test_sm2_uses_mean_for_multi_kp_instead_of_max(self):
        """多知识点题取均值：0.95 与 0.20 的均值 0.575 不触发 1.2 倍放大。"""
        UserKPMastery.objects.create(user=self.user, kp=self.kp1, p_mastery=0.95)
        UserKPMastery.objects.create(user=self.user, kp=self.kp2, p_mastery=0.20)
        self._schedule()
        r = self._submit(self.quiz, [{'question_id': self.q.id, 'selected': 'C'}])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ReviewSchedule.objects.get(user=self.user, question=self.q).interval_days, 15)

    def test_bkt_guess_depends_on_question_type(self):
        """BKT 猜测概率按题型区分：判断 0.50、单选 0.25、多选 0.10，答错时后验不同。"""
        results = {}
        for qtype in ('single', 'multiple', 'true_false'):
            kp = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name=f'题型-{qtype}')
            update_mastery(self.user, kp, False, question_type=qtype)
            results[qtype] = UserKPMastery.objects.get(user=self.user, kp=kp).p_mastery
        # 猜测概率越高，答错带来的负向证据越弱，后验掌握度越高
        self.assertGreater(results['true_false'], results['single'])
        self.assertGreater(results['single'], results['multiple'])

    def test_review_schedule_kp_filled_by_highest_weight(self):
        """答题后 ReviewSchedule.kp 写入权重最高的知识点。"""
        self._submit(self.quiz, [{'question_id': self.q.id, 'selected': 'A'}])
        schedule = ReviewSchedule.objects.get(user=self.user, question=self.q)
        self.assertEqual(schedule.kp_id, self.kp1.id)

    def test_breakdown_error_types_and_partial_score(self):
        """多选题错因分类与参考部分得分；主分保持严格全对口径。"""
        multi = Question.objects.create(
            quiz=self.quiz, stem='哪些属于事务特性？',
            options=['原子性', '一致性', '隔离性', '持久性', '并发性'],
            answer='ABCD', explanation='ACID', question_type='multiple',
        )
        r = self._submit(self.quiz, [
            {'question_id': self.q.id, 'selected': 'C'},          # 单选全对
            {'question_id': multi.id, 'selected': 'ABC'},        # 漏选无错选 -> 0.5
        ])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['score'], 1)  # 主分严格全对，多选漏选不计 1 分
        details = {d['question_id']: d for d in r.data['answers_detail']}
        self.assertIsNone(details[self.q.id]['error_type'])
        self.assertEqual(details[multi.id]['error_type'], 'missing')
        self.assertEqual(details[multi.id]['partial_score'], 0.5)
        self.assertEqual(r.data['breakdown']['partial_score'], 1.5)
        self.assertEqual(r.data['breakdown']['by_type']['multiple']['total'], 1)
        self.assertEqual(r.data['breakdown']['by_type']['multiple']['correct'], 0)
        self.assertEqual(r.data['breakdown']['error_types'], {'missing': 1})

        # 含错项、未作答的错因分类
        r2 = self._submit(self.quiz, [
            {'question_id': self.q.id, 'selected': ''},
            {'question_id': multi.id, 'selected': 'ABCE'},
        ])
        d2 = {d['question_id']: d for d in r2.data['answers_detail']}
        self.assertEqual(d2[self.q.id]['error_type'], 'blank')
        self.assertEqual(d2[multi.id]['error_type'], 'extra')
        self.assertEqual(d2[multi.id]['partial_score'], 0.0)
        self.assertEqual(r2.data['breakdown']['error_types'], {'blank': 1, 'extra': 1})

        att = QuizAttempt.objects.get(id=r.data['attempt_id'])
        self.assertEqual(att.breakdown['partial_score'], 1.5)
        self.assertIn('breakdown', self.client.get(f'/api/v1/quizzes/{self.quiz.id}/attempts/').data['results'][0])

    def test_adaptive_pool_excludes_practice_copies(self):
        """自适应候选池只取原始题，不把练习卷副本当新题。"""
        practice = Quiz.objects.create(
            note=None, user=self.user, status='completed', is_practice=True, question_count=1
        )
        copy = Question.objects.create(
            quiz=practice, stem=self.q.stem, options=self.q.options,
            answer=self.q.answer, question_type=self.q.question_type, origin=self.q,
        )
        QuestionKnowledgePoint.objects.create(question=copy, kp=self.kp1)
        selected, _ = select_adaptive_questions(self.user, count=10)
        self.assertEqual([q.id for q in selected], [self.q.id])

    def test_learning_curve_excludes_practice_by_default(self):
        """学习曲线默认只含正式测验，include_practice=1 时附带 quiz_type 标记。"""
        self._submit(self.quiz, [{'question_id': self.q.id, 'selected': 'A'}])
        practice = Quiz.objects.create(
            note=None, user=self.user, status='completed', is_practice=True, question_count=1
        )
        copy = Question.objects.create(
            quiz=practice, stem=self.q.stem, options=self.q.options,
            answer=self.q.answer, question_type=self.q.question_type, origin=self.q,
        )
        self._submit(practice, [{'question_id': copy.id, 'selected': copy.answer}])

        default = self.client.get('/api/v1/learning/curve/')
        self.assertEqual(len(default.data['curve']), 1)
        self.assertEqual(default.data['curve'][0]['quiz_type'], 'formal')

        full = self.client.get('/api/v1/learning/curve/', {'include_practice': 1})
        self.assertEqual(len(full.data['curve']), 2)
        self.assertIn('practice', [r['quiz_type'] for r in full.data['curve']])

    def test_prune_stale_practice_quizzes_keeps_attempted_and_formal(self):
        """只清理过期且无作答记录的练习卷；有作答记录与正式测验保留。"""
        stale = Quiz.objects.create(note=None, user=self.user, is_practice=True, status='completed')
        attempted = Quiz.objects.create(note=None, user=self.user, is_practice=True, status='completed')
        formal = Quiz.objects.create(note=self.note, user=self.user, is_practice=False, status='completed')
        for qz in (stale, attempted, formal):
            Question.objects.create(
                quiz=qz, stem=f'{qz.id}题干', options=['A', 'B'], answer='A',
            )
        old = timezone.now() - timedelta(days=31)
        Quiz.objects.filter(id__in=[stale.id, attempted.id, formal.id]).update(created_at=old)
        QuizAttempt.objects.create(quiz=attempted, user=self.user, score=1, total=1, correct_rate=1.0)

        deleted = prune_stale_practice_quizzes(user=self.user)
        self.assertEqual(deleted, 1)
        self.assertFalse(Quiz.objects.filter(id=stale.id).exists())
        self.assertTrue(Quiz.objects.filter(id=attempted.id).exists())
        self.assertTrue(Quiz.objects.filter(id=formal.id).exists())

    def test_repractice_limit_validation(self):
        """re-practice 的 limit 严格校验 1—50（非法 400），合法时题量在 [1, 50]。"""
        WrongQuestion.objects.create(
            user=self.user, question=self.q, quiz=self.quiz, user_answer='A'
        )
        for payload in ({'limit': 'abc'}, {'limit': 999}, {'limit': 0}, {'limit': True}):
            r = self.client.post('/api/v1/wrong-questions/re-practice/', payload, format='json')
            self.assertEqual(r.status_code, 400)
        r = self.client.post(
            '/api/v1/wrong-questions/re-practice/', {'limit': 5}, format='json'
        )
        self.assertEqual(r.status_code, 200)
        pq = Quiz.objects.get(id=r.data['practice_quiz_id'])
        self.assertTrue(pq.is_practice)
        self.assertGreaterEqual(pq.question_count, 1)
        self.assertLessEqual(pq.question_count, 50)
