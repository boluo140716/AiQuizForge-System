from unittest.mock import patch

from notes.tests import BaseAPITestCase
from notes.models import (
    Notebook, Note, Quiz, Question, WrongQuestion, QuizAttempt,
    KnowledgePoint, QuestionKnowledgePoint, UserKPMastery, ReviewSchedule,
)


class AttemptP0Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='操作系统', user=self.user)
        self.note = Note.objects.create(
            title='调度算法', content_md='内容', content_plain='内容' * 20,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status='completed', question_count=2
        )
        self.q1 = Question.objects.create(
            quiz=self.quiz, stem='哪种属于非抢占式调度？',
            options=['先来先出', '时间片轮转', '优先级', '多级反馈'],
            answer='A', explanation='先来先出不抢占', question_type='single',
        )
        self.q2 = Question.objects.create(
            quiz=self.quiz, stem='时间片轮转属于哪类调度？',
            options=['抢占式', '非抢占式', '静态', '动态'],
            answer='A', explanation='按时间片抢占', question_type='single',
        )
        self.kp1 = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='调度概念')
        self.kp2 = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='时间片')
        QuestionKnowledgePoint.objects.create(question=self.q1, kp=self.kp1)
        QuestionKnowledgePoint.objects.create(question=self.q2, kp=self.kp2)
        UserKPMastery.objects.create(user=self.user, kp=self.kp1, p_mastery=0.30, attempts=0)
        UserKPMastery.objects.create(user=self.user, kp=self.kp2, p_mastery=0.30, attempts=0)

    def _submit(self, quiz, answers, key=None):
        headers = {'HTTP_IDEMPOTENCY_KEY': key} if key else {}
        return self.client.post(
            f'/api/v1/quizzes/{quiz.id}/attempt/',
            {'answers': answers},
            format='json',
            **headers,
        )

    def test_repractice_copies_kp_shuffles_and_updates_original_mastery(self):
        """错题重练副本复制知识点、打乱选项，答题后按原题更新 BKT 并消解错题。"""
        r = self._submit(self.quiz, [
            {'question_id': self.q1.id, 'selected': 'B'},
            {'question_id': self.q2.id, 'selected': 'A'},
        ])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(WrongQuestion.objects.get().question_id, self.q1.id)

        r = self.client.post('/api/v1/wrong-questions/re-practice/', {'limit': 5}, format='json')
        self.assertEqual(r.status_code, 200)
        pq = Quiz.objects.get(id=r.data['practice_quiz_id'])
        copy = pq.questions.get()
        self.assertEqual(copy.origin_id, self.q1.id)
        self.assertNotEqual(copy.options, self.q1.options)
        self.assertEqual(copy.options[ord(copy.answer) - 65], self.q1.options[0])
        self.assertEqual(list(copy.kp_links.values_list('kp_id', flat=True)), [self.kp1.id])

        # 副本答对：原题 BKT 上升、错题自动移出、复习排程记在原题
        r = self._submit(pq, [{'question_id': copy.id, 'selected': copy.answer}])
        self.assertEqual(r.status_code, 200)
        self.assertGreater(UserKPMastery.objects.get(user=self.user, kp=self.kp1).p_mastery, 0.30)
        self.assertEqual(WrongQuestion.objects.count(), 0)
        self.assertEqual(ReviewSchedule.objects.get(user=self.user, question=self.q1).repetitions, 1)

        # 再答错：错题按原题记录，保留笔记归属
        r = self._submit(pq, [{'question_id': copy.id, 'selected': 'B' if copy.answer != 'B' else 'A'}])
        self.assertEqual(r.status_code, 200)
        wq = WrongQuestion.objects.get()
        self.assertEqual(wq.question_id, self.q1.id)
        self.assertEqual(wq.quiz_id, self.quiz.id)
        self.assertEqual(wq.wrong_count, 1)

    def test_wrong_question_deduped_by_origin_and_filterable(self):
        """同一原题的副本答错不新建错题，按笔记本筛选可命中。"""
        self._submit(self.quiz, [
            {'question_id': self.q1.id, 'selected': 'B'},
            {'question_id': self.q2.id, 'selected': 'A'},
        ])
        r = self.client.post('/api/v1/quizzes/adaptive/', {'count': 5}, format='json')
        self.assertEqual(r.status_code, 200)
        pq = Quiz.objects.get(id=r.data['practice_quiz_id'])
        # q1 副本再答错一次，q2 副本答对，避免产生新的错题
        self._submit(pq, [
            {'question_id': c.id,
             'selected': (('B' if c.answer != 'B' else 'A') if c.stem == self.q1.stem else c.answer)}
            for c in pq.questions.all()
        ])

        self.assertEqual(WrongQuestion.objects.count(), 1)
        wq = WrongQuestion.objects.get()
        self.assertEqual(wq.question_id, self.q1.id)
        self.assertEqual(wq.wrong_count, 2)

        listed = self.client.get('/api/v1/wrong-questions/list/', {'notebook_id': self.nb.id})
        results = listed.data.get('results', listed.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['note_title'], '调度算法')

    def test_unsubmitted_questions_counted_as_wrong_for_mastery_and_wrongbook(self):
        """只提交部分答案时，未提交题目按空作答补齐并同步 BKT/错题本。"""
        r = self._submit(self.quiz, [{'question_id': self.q1.id, 'selected': 'A'}])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['score'], 1)
        self.assertEqual(r.data['total'], 2)
        self.assertEqual(len(r.data['answers_detail']), 2)
        blank = next(a for a in r.data['answers_detail'] if a['question_id'] == self.q2.id)
        self.assertEqual(blank['selected'], '')
        self.assertFalse(blank['is_right'])
        self.assertEqual(WrongQuestion.objects.get().question_id, self.q2.id)
        self.assertLess(UserKPMastery.objects.get(user=self.user, kp=self.kp2).p_mastery, 0.30)

    def test_duplicate_question_id_rejected(self):
        r = self._submit(self.quiz, [
            {'question_id': self.q1.id, 'selected': 'A'},
            {'question_id': self.q1.id, 'selected': 'A'},
        ])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(QuizAttempt.objects.count(), 0)

    @patch('notes.views.cache.set')
    @patch('notes.views.cache.get', return_value=None)
    def test_idempotency_key_enforced_by_db_even_if_cache_misses(self, _cache_get, _cache_set):
        key = 'p0-dup-key'
        payload = [{'question_id': self.q1.id, 'selected': 'A'},
                   {'question_id': self.q2.id, 'selected': 'A'}]
        r1 = self._submit(self.quiz, payload, key=key)
        r2 = self._submit(self.quiz, payload, key=key)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r1.data['attempt_id'], r2.data['attempt_id'])
        self.assertEqual(QuizAttempt.objects.count(), 1)
        self.assertEqual(UserKPMastery.objects.get(user=self.user, kp=self.kp1).attempts, 1)
