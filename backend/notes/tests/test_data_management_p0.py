"""学习数据管理 P0 修复：题目 CSV 来源与练习副本隔离、全量导出回收站隔离、回收站计数一致。"""
import csv
import io
import json
from datetime import timedelta

from django.utils import timezone

from notes.tests import BaseAPITestCase
from notes.models import (
    Notebook, Note, Quiz, Question, QuizAttempt, WrongQuestion,
    KnowledgePoint, UserKPMastery, ReviewSchedule,
)
from notes.views import _create_practice_quiz


class QuestionCsvExportP0Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='导出本', user=self.user)
        self.note = Note.objects.create(
            title='正式笔记', content_md='正文', content_plain='正文',
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status='completed',
            is_practice=False, question_count=1,
        )
        self.kp = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='矩阵')
        self.question = Question.objects.create(
            quiz=self.quiz, stem='正式题干', options=['甲', '乙', '丙', '丁'],
            answer='A', explanation='正式解析',
        )

    def _rows(self):
        r = self.client.get('/api/v1/io/export/')
        self.assertEqual(r.status_code, 200)
        body = r.content.decode('utf-8-sig')
        return list(csv.DictReader(io.StringIO(body)))

    def test_csv_excludes_practice_copies_and_adds_source_columns(self):
        practice = _create_practice_quiz(self.user, note=self.note, question_count=1)
        Question.objects.create(
            quiz=practice, stem='正式题干', options=['乙', '甲', '丙', '丁'],
            answer='B', explanation='副本解析', origin=self.question,
        )
        rows = self._rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['题干'], '正式题干')
        self.assertEqual(row['答案'], 'A')
        self.assertEqual(row['题目ID'], str(self.question.id))
        self.assertEqual(row['测验ID'], str(self.quiz.id))
        self.assertEqual(row['笔记'], '正式笔记')
        self.assertEqual(row['笔记本'], '导出本')
        self.assertEqual(row['原题ID'], '')

    def test_csv_excludes_trash_notes_and_notebooks(self):
        now = timezone.now()
        nb2 = Notebook.objects.create(name='待删本', user=self.user)
        note2 = Note.objects.create(
            title='待删笔记', content_md='x', content_plain='x',
            notebook=nb2, user=self.user, is_deleted=True, deleted_at=now,
        )
        q2 = Quiz.objects.create(note=note2, user=self.user, status='completed', is_practice=False)
        Question.objects.create(quiz=q2, stem='回收站笔记的题', options=['甲', '乙'], answer='A')

        nb3 = Notebook.objects.create(name='待删笔记本', user=self.user,
                                      is_deleted=True, deleted_at=now)
        note3 = Note.objects.create(
            title='随本删除笔记', content_md='x', content_plain='x',
            notebook=nb3, user=self.user, is_deleted=True, deleted_at=now,
        )
        q3 = Quiz.objects.create(note=note3, user=self.user, status='completed', is_practice=False)
        Question.objects.create(quiz=q3, stem='回收站笔记本的题', options=['甲', '乙'], answer='A')

        rows = self._rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['题干'], '正式题干')


class LearningExportTrashIsolationTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='活跃本', user=self.user)
        self.note = Note.objects.create(
            title='活跃笔记', content_md='正文', content_plain='正文',
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(note=self.note, user=self.user,
                                        status='completed', question_count=1)
        self.q = Question.objects.create(
            quiz=self.quiz, stem='活跃题', options=['甲', '乙'], answer='A',
        )
        self.kp = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='活跃知识点')
        QuizAttempt.objects.create(quiz=self.quiz, user=self.user, score=1, total=1, correct_rate=1.0)
        WrongQuestion.objects.create(user=self.user, question=self.q, quiz=self.quiz, user_answer='B')
        ReviewSchedule.objects.create(
            user=self.user, question=self.q, kp=self.kp,
            due_at=timezone.now() + timedelta(days=1),
        )
        UserKPMastery.objects.create(user=self.user, kp=self.kp, p_mastery=0.5)

    def test_export_excludes_all_soft_deleted_associations(self):
        now = timezone.now()
        nb2 = Notebook.objects.create(name='回收本', user=self.user,
                                      is_deleted=True, deleted_at=now)
        note2 = Note.objects.create(
            title='回收笔记', content_md='x', content_plain='x',
            notebook=nb2, user=self.user, is_deleted=True, deleted_at=now,
        )
        quiz2 = Quiz.objects.create(note=note2, user=self.user, status='completed')
        q2 = Question.objects.create(quiz=quiz2, stem='回收题', options=['甲', '乙'], answer='A')
        kp2 = KnowledgePoint.objects.create(user=self.user, notebook=nb2, name='回收知识点')
        QuizAttempt.objects.create(quiz=quiz2, user=self.user, score=0, total=1, correct_rate=0.0)
        WrongQuestion.objects.create(user=self.user, question=q2, quiz=quiz2, user_answer='B')
        ReviewSchedule.objects.create(user=self.user, question=q2, kp=kp2, due_at=now)
        UserKPMastery.objects.create(user=self.user, kp=kp2, p_mastery=0.2)

        # 笔记本身未删但所属笔记本已软删除的异常边界也不得导出
        nb3 = Notebook.objects.create(name='异常本', user=self.user,
                                      is_deleted=True, deleted_at=now)
        note3 = Note.objects.create(
            title='异常活跃笔记', content_md='x', content_plain='x',
            notebook=nb3, user=self.user,
        )
        quiz3 = Quiz.objects.create(note=note3, user=self.user, status='completed')
        Question.objects.create(quiz=quiz3, stem='异常题', options=['甲', '乙'], answer='A')

        r = self.client.get('/api/v1/learning/export/')
        self.assertEqual(r.status_code, 200)
        data = json.loads(b''.join(r.streaming_content).decode('utf-8'))
        self.assertEqual([n['title'] for n in data['notes']], ['活跃笔记'])
        self.assertEqual([n['name'] for n in data['notebooks']], ['活跃本'])
        self.assertEqual([q['stem'] for q in data['questions']], ['活跃题'])
        self.assertEqual(len(data['quizzes']), 1)
        self.assertEqual(len(data['attempts']), 1)
        self.assertEqual(data['attempts'][0]['quiz_id'], self.quiz.id)
        self.assertEqual(len(data['wrong_questions']), 1)
        self.assertEqual(data['wrong_questions'][0]['question_id'], self.q.id)
        self.assertEqual([k['name'] for k in data['knowledge_points']], ['活跃知识点'])
        self.assertEqual(len(data['mastery']), 1)
        self.assertEqual(len(data['review_schedule']), 1)
        self.assertEqual(data['review_schedule'][0]['kp'], '活跃知识点')


class TrashCountConsistencyTests(BaseAPITestCase):
    def test_notebook_note_count_matches_batch_restore(self):
        nb = Notebook.objects.create(name='回收本', user=self.user)
        batch_note = Note.objects.create(
            title='同批笔记', content_md='a', content_plain='a',
            notebook=nb, user=self.user,
        )
        early_note = Note.objects.create(
            title='先单独删除的笔记', content_md='b', content_plain='b',
            notebook=nb, user=self.user,
        )
        early_time = timezone.now() - timedelta(days=1)
        early_note.is_deleted = True
        early_note.deleted_at = early_time
        early_note.save(update_fields=['is_deleted', 'deleted_at'])

        self.assertEqual(self.client.delete(f'/api/v1/notebooks/{nb.id}/').status_code, 204)
        trash = self.client.get('/api/v1/trash/')
        self.assertEqual(trash.status_code, 200)
        nb_item = next(x for x in trash.data['notebooks'] if x['id'] == nb.id)
        self.assertEqual(nb_item['note_count'], 1)
        self.assertEqual(nb_item['detached_note_count'], 1)

        self.assertEqual(self.client.post(f'/api/v1/trash/notebooks/{nb.id}/').status_code, 200)
        self.assertTrue(Note.objects.filter(id=batch_note.id).exists())
        self.assertFalse(Note.objects.filter(id=early_note.id).exists())
        self.assertTrue(Note.all_objects.filter(id=early_note.id, is_deleted=True).exists())

        # 笔记本恢复后，此前单独删除的笔记可单独恢复
        self.assertEqual(self.client.post(f'/api/v1/trash/notes/{early_note.id}/').status_code, 200)
        self.assertTrue(Note.objects.filter(id=early_note.id).exists())
