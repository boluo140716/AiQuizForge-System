import json

from django.utils import timezone

from notes.tests import BaseAPITestCase
from notes.models import (Notebook, Note, Quiz, Question, QuizAttempt,
                          KnowledgePoint, QuestionKnowledgePoint, UserKPMastery)


class ExportLearningDataTests(BaseAPITestCase):
    """全量学习数据导出：笔记、题目、答题、掌握度、复习排程都要在。"""

    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='导出本', user=self.user)
        self.note = Note.objects.create(
            title='导出笔记', content_md='# 导出\n内容 ' * 5,
            content_plain='导出 内容 ' * 5,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(note=self.note, user=self.user,
                                        status='completed', question_count=1)
        self.question = Question.objects.create(
            quiz=self.quiz, stem='导出的题干是什么？',
            options=['A项', 'B项', 'C项', 'D项'], answer='A', explanation='解析',
        )
        self.kp = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='导出知识点')
        QuestionKnowledgePoint.objects.create(question=self.question, kp=self.kp)
        QuizAttempt.objects.create(
            quiz=self.quiz, user=self.user, score=1, total=1, correct_rate=1.0,
            answers_detail=[{'question_id': self.question.id, 'selected': 'A', 'is_right': True}],
        )
        UserKPMastery.objects.create(user=self.user, kp=self.kp, p_mastery=0.66,
                                     attempts=1, correct=1)

    def test_export_json_contains_all_sections(self):
        r = self.client.get('/api/v1/learning/export/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment', r['Content-Disposition'])
        data = json.loads(b''.join(r.streaming_content).decode('utf-8'))

        self.assertEqual(data['export_version'], 3)
        self.assertEqual(len(data['notebooks']), 1)
        self.assertEqual(len(data['notes']), 1)
        self.assertEqual(data['notes'][0]['title'], '导出笔记')
        self.assertIn('# 导出', data['notes'][0]['content_md'])
        self.assertEqual(len(data['knowledge_points']), 1)
        self.assertEqual(len(data['quizzes']), 1)
        self.assertEqual(len(data['questions']), 1)
        self.assertEqual(data['questions'][0]['knowledge_points'], ['导出知识点'])
        self.assertEqual(len(data['attempts']), 1)
        self.assertEqual(len(data['mastery']), 1)
        self.assertAlmostEqual(data['mastery'][0]['p_mastery'], 0.66, places=2)
        self.assertEqual(len(data['review_schedule']), 0)

    def test_export_excludes_deleted_notes(self):
        self.note.is_deleted = True
        self.note.deleted_at = timezone.now()
        self.note.save(update_fields=['is_deleted', 'deleted_at'])

        r = self.client.get('/api/v1/learning/export/')
        data = json.loads(b''.join(r.streaming_content).decode('utf-8'))
        self.assertEqual(len(data['notes']), 0)
        self.assertEqual(len(data['quizzes']), 0)
