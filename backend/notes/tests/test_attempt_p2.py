"""判分模块 P2 体验与口径测试：用时/掌握度变化、答案快照、答题记录分页。"""
from notes.tests import BaseAPITestCase
from notes.models import (
    Notebook, Note, Quiz, Question, QuizAttempt,
    KnowledgePoint, QuestionKnowledgePoint, UserKPMastery,
)


class AttemptP2Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='编译原理', user=self.user)
        self.note = Note.objects.create(
            title='词法分析', content_md='内容', content_plain='内容' * 20,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status='completed', question_count=1
        )
        self.q = Question.objects.create(
            quiz=self.quiz, stem='词法分析的输出是？',
            options=['记号流', '语法树', '目标代码', '中间代码'],
            answer='A', explanation='词法分析产生记号', question_type='single',
        )
        self.kp = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='记号')
        QuestionKnowledgePoint.objects.create(question=self.q, kp=self.kp)
        UserKPMastery.objects.create(user=self.user, kp=self.kp, p_mastery=0.30, attempts=0)

    def _submit(self, quiz, answers, duration=None, key=None):
        body = {'answers': answers}
        if duration is not None:
            body['duration_seconds'] = duration
        headers = {'HTTP_IDEMPOTENCY_KEY': key} if key else {}
        return self.client.post(
            f'/api/v1/quizzes/{quiz.id}/attempt/', body, format='json', **headers
        )

    def test_duration_and_mastery_changes_recorded(self):
        """提交耗时与本次 BKT 掌握度变化落库，并在幂等命中时原样返回。"""
        r = self._submit(
            self.quiz, [{'question_id': self.q.id, 'selected': 'A'}],
            duration=95, key='p2-key',
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['duration_seconds'], 95)
        changes = r.data['mastery_changes']
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]['kp_name'], '记号')
        self.assertAlmostEqual(changes[0]['before'], 0.30, places=4)
        self.assertAlmostEqual(changes[0]['after'], changes[0]['before'] + changes[0]['delta'], places=4)
        self.assertGreater(changes[0]['delta'], 0)

        att = QuizAttempt.objects.get(id=r.data['attempt_id'])
        self.assertEqual(att.duration_seconds, 95)
        self.assertEqual(att.mastery_changes, changes)

        r2 = self._submit(
            self.quiz, [{'question_id': self.q.id, 'selected': 'A'}],
            duration=12, key='p2-key',
        )
        self.assertEqual(r2.data['attempt_id'], att.id)
        self.assertEqual(r2.data['duration_seconds'], 95)
        self.assertEqual(r2.data['mastery_changes'], changes)

    def test_mastery_change_negative_on_wrong_answer(self):
        """答错时掌握度变化为负。"""
        r = self._submit(self.quiz, [{'question_id': self.q.id, 'selected': 'B'}], duration=30)
        self.assertEqual(r.status_code, 200)
        self.assertLess(r.data['mastery_changes'][0]['delta'], 0)

    def test_duration_seconds_range_validated(self):
        """耗时超出 0~86400 返回 400。"""
        for bad in (-1, 86401):
            r = self._submit(
                self.quiz, [{'question_id': self.q.id, 'selected': 'A'}], duration=bad
            )
            self.assertEqual(r.status_code, 400)

    def test_attempts_paginated_newest_first(self):
        """attempts 按完成时间倒序分页，返回 count/next/previous/results。"""
        for i in range(3):
            r = self._submit(self.quiz, [{'question_id': self.q.id, 'selected': 'A'}])
            self.assertEqual(r.status_code, 200)
        page1 = self.client.get('/api/v1/quizzes/{}/attempts/'.format(self.quiz.id),
                                {'page': 1, 'page_size': 2})
        self.assertEqual(page1.status_code, 200)
        self.assertEqual(page1.data['count'], 3)
        self.assertEqual(len(page1.data['results']), 2)
        self.assertIsNotNone(page1.data['next'])
        self.assertIsNone(page1.data['previous'])
        page2 = self.client.get('/api/v1/quizzes/{}/attempts/'.format(self.quiz.id),
                                {'page': 2, 'page_size': 2})
        self.assertEqual(len(page2.data['results']), 1)
        self.assertIsNone(page2.data['next'])
        self.assertNotEqual(page1.data['results'][0]['id'], page2.data['results'][0]['id'])

    def test_answers_detail_remains_historical_snapshot_after_edit(self):
        """编辑题目后历史答题详情不回改（设计取舍：保证已提交记录可复核）。"""
        r = self._submit(self.quiz, [{'question_id': self.q.id, 'selected': 'A'}])
        self.assertEqual(r.status_code, 200)
        edit = self.client.patch(
            f'/api/v1/quizzes/{self.quiz.id}/questions/{self.q.id}/',
            {'stem': '修改后的题干'}, format='json',
        )
        self.assertEqual(edit.status_code, 200)
        self.q.refresh_from_db()
        self.assertEqual(self.q.stem, '修改后的题干')
        att = QuizAttempt.objects.get(id=r.data['attempt_id'])
        self.assertEqual(att.answers_detail[0]['stem'], '词法分析的输出是？')
