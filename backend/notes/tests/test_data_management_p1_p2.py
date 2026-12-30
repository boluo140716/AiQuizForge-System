"""学习数据管理 P1/P2 修复回归：导入校验与原子性、CSV 安全、ZIP 结构、回收站批量、备份回灌。"""
import csv
import io
import json
import threading
import zipfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from notes.models import (
    Notebook, Note, NoteVersion, Quiz, Question, QuizAttempt, WrongQuestion,
    KnowledgePoint, UserKPMastery, ReviewSchedule,
)
from notes.tests import BaseAPITestCase
from notes.views import _get_or_create_default_import_notebook

User = get_user_model()


class ImportP1Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='导入目标', user=self.user)

    def _upload(self, name='a.md', content='# 正文\n内容'):
        return SimpleUploadedFile(name, content.encode('utf-8'), content_type='text/markdown')

    def test_rejects_unknown_or_others_notebook(self):
        other_nb = Notebook.objects.create(name='他人本', user=self.other_user)
        for bad_id in (999999, 'not-an-int', other_nb.id):
            r = self.client.post(
                '/api/v1/io/import/',
                {'files': [self._upload()], 'notebook_id': bad_id},
                format='multipart',
            )
            self.assertEqual(r.status_code, 400)
            self.assertIn('目标笔记本', r.data['detail'])
        self.assertEqual(Note.objects.filter(user=self.user).count(), 0)

    def test_import_is_atomic_on_midway_failure(self):
        files = [self._upload('第一篇.md'), self._upload('第二篇.md')]
        original_create = Note.objects.create
        calls = {'n': 0}

        def fail_second(*args, **kwargs):
            calls['n'] += 1
            if calls['n'] == 2:
                raise RuntimeError('模拟写入中断')
            return original_create(*args, **kwargs)

        with patch.object(Note.objects, 'create', side_effect=fail_second):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    '/api/v1/io/import/',
                    {'files': files, 'notebook_id': self.nb.id},
                    format='multipart',
                )
        self.assertEqual(Note.objects.filter(user=self.user, notebook=self.nb).count(), 0)

    def test_import_returns_skip_reasons_and_notebook(self):
        files = [
            self._upload('合法.md', '内容'),
            SimpleUploadedFile('拒绝.pdf', b'%PDF', content_type='application/pdf'),
            self._upload('空白.md', '   '),
        ]
        r = self.client.post(
            '/api/v1/io/import/',
            {'files': files, 'notebook_id': self.nb.id},
            format='multipart',
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['created'], 1)
        self.assertEqual(r.data['skipped'], 2)
        self.assertEqual(r.data['notebook_id'], self.nb.id)
        self.assertEqual(r.data['notebook_name'], '导入目标')
        self.assertEqual(len(r.data['skipped_reasons']), 2)
        self.assertEqual(
            sorted(x['reason'] for x in r.data['skipped_reasons']),
            ['仅支持 .md/.markdown/.txt', '文件内容为空'],
        )


class ConcurrentDefaultImportNotebookTests(TransactionTestCase):
    """并发导入未指定笔记本时，不得生成多个同名「导入笔记」。"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='conc_import_user', password='concpass123', email='concimport@example.com'
        )

    def test_concurrent_default_notebook_single_instance(self):
        barrier = threading.Barrier(2)
        results = []

        def worker():
            user = User.objects.get(pk=self.user.pk)
            barrier.wait()
            with transaction.atomic():
                results.append(_get_or_create_default_import_notebook(user).id)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(len(results), 2)
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(Notebook.objects.filter(user=self.user, name='导入笔记').count(), 1)


class CsvSafetyP1Tests(BaseAPITestCase):
    def test_csv_escapes_formula_and_expands_option_columns(self):
        quiz = Quiz.objects.create(
            note=None, user=self.user, status='completed', is_practice=False, question_count=1
        )
        Question.objects.create(
            quiz=quiz, stem='=1+1 会执行吗？',
            options=['=HYPERLINK("http://evil")', '@SUM(A1:A2)', '-2+3', '+1', '第五个选项', '第六个选项'],
            answer='A', explanation='=CMD()', question_type='single',
        )
        r = self.client.get('/api/v1/io/export/')
        self.assertEqual(r.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig'))))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertIn('选项F', row)
        self.assertEqual(row['选项E'], '第五个选项')
        self.assertEqual(row['选项F'], '第六个选项')
        self.assertEqual(row['题干'], "'=1+1 会执行吗？")
        self.assertEqual(row['选项A'], "'=HYPERLINK(\"http://evil\")")
        self.assertEqual(row['选项B'], "'@SUM(A1:A2)")
        self.assertEqual(row['选项C'], "'-2+3")
        self.assertEqual(row['选项D'], "'+1")
        self.assertEqual(row['解析'], "'=CMD()")


class BackupStructureP1Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='结构本', user=self.user)
        self.note = Note.objects.create(
            title='有历史的笔记', content_md='# 当前', content_plain='当前',
            notebook=self.nb, user=self.user, tags=['高频'],
        )
        self.version = NoteVersion.objects.create(
            user=self.user, note=self.note, title='旧标题',
            content_md='# 旧版本', content_plain='旧版本', tags=['旧'],
        )

    def test_notes_zip_keeps_notebook_dir_manifest_and_versions(self):
        r = self.client.get('/api/v1/io/export-notes/')
        self.assertEqual(r.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            names = zf.namelist()
            self.assertIn('manifest.json', names)
            manifest = json.loads(zf.read('manifest.json').decode('utf-8'))
            self.assertEqual(manifest['export_version'], 2)
            self.assertEqual(len(manifest['notebooks']), 1)
            self.assertEqual(manifest['notes'][0]['title'], '有历史的笔记')
            self.assertEqual(len(manifest['note_versions']), 1)
            self.assertTrue(manifest['notes'][0]['path'].startswith('结构本_'))
            self.assertIn('/_versions/', manifest['note_versions'][0]['path'])
            self.assertEqual(zf.read(manifest['notes'][0]['path']).decode('utf-8'), '# 当前')
            self.assertEqual(zf.read(manifest['note_versions'][0]['path']).decode('utf-8'), '# 旧版本')

    def test_learning_export_includes_note_versions(self):
        r = self.client.get('/api/v1/learning/export/')
        self.assertEqual(r.status_code, 200)
        data = json.loads(b''.join(r.streaming_content).decode('utf-8'))
        self.assertEqual(data['export_version'], 3)
        self.assertEqual(len(data['note_versions']), 1)
        self.assertEqual(data['note_versions'][0]['content_md'], '# 旧版本')
        self.assertEqual(data['note_versions'][0]['notebook'], '结构本')


class TrashBatchP2Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb1 = Notebook.objects.create(name='批量本一', user=self.user)
        self.nb2 = Notebook.objects.create(name='批量本二', user=self.user)
        self.n1 = Note.objects.create(
            title='批量笔记一', content_md='a', content_plain='a',
            notebook=self.nb1, user=self.user,
        )
        self.n2 = Note.objects.create(
            title='批量笔记二', content_md='b', content_plain='b',
            notebook=self.nb2, user=self.user,
        )

    def _soft_delete(self, obj):
        obj.is_deleted = True
        obj.deleted_at = timezone.now()
        obj.save(update_fields=['is_deleted', 'deleted_at'])

    def test_trash_search_kind_and_pagination_validation(self):
        self._soft_delete(self.n1)
        self._soft_delete(self.n2)
        r = self.client.get('/api/v1/trash/', {'q': '笔记一', 'kind': 'notes'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data['notes']), 1)
        self.assertEqual(len(r.data['notebooks']), 0)

        paged = self.client.get('/api/v1/trash/', {'kind': 'notes', 'page': 1, 'page_size': 1})
        self.assertEqual(paged.status_code, 200)
        self.assertEqual(paged.data['count'], 2)
        self.assertEqual(paged.data['total_pages'], 2)
        self.assertEqual(len(paged.data['notes']), 1)

        bad = self.client.get('/api/v1/trash/', {'page_size': 0})
        self.assertEqual(bad.status_code, 400)
        bad_kind = self.client.get('/api/v1/trash/', {'kind': 'invalid'})
        self.assertEqual(bad_kind.status_code, 400)

    def test_batch_restore_and_purge(self):
        self._soft_delete(self.n1)
        self._soft_delete(self.n2)
        r = self.client.post('/api/v1/trash/batch/', {
            'kind': 'notes', 'action': 'restore', 'ids': [self.n1.id, self.n2.id, 999999],
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['succeeded'], [self.n1.id, self.n2.id])
        self.assertEqual(len(r.data['failed']), 1)
        self.assertTrue(Note.objects.filter(id=self.n1.id).exists())
        self.assertTrue(Note.objects.filter(id=self.n2.id).exists())

        self._soft_delete(self.n1)
        self._soft_delete(self.n2)
        r = self.client.post('/api/v1/trash/batch/', {
            'kind': 'notes', 'action': 'purge', 'ids': [self.n1.id, self.n2.id],
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data['succeeded']), 2)
        self.assertFalse(Note.all_objects.filter(id=self.n1.id).exists())

    def test_batch_validation(self):
        r = self.client.post('/api/v1/trash/batch/', {
            'kind': 'notes', 'action': 'purge', 'ids': [],
        }, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.client.post('/api/v1/trash/batch/', {
            'kind': 'notes', 'action': 'unknown', 'ids': [1],
        }, format='json')
        self.assertEqual(r.status_code, 400)


class LearningDataImportP2Tests(BaseAPITestCase):
    """全量 JSON 备份可回灌到另一账号，且重复导入幂等。"""

    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='备份本', user=self.user)
        self.note = Note.objects.create(
            title='备份笔记', content_md='# 备份内容', content_plain='备份内容',
            notebook=self.nb, user=self.user, tags=['标签A'],
        )
        NoteVersion.objects.create(
            user=self.user, note=self.note, title='备份笔记旧版',
            content_md='# 旧内容', content_plain='旧内容',
        )
        self.quiz = Quiz.objects.create(
            note=self.note, user=self.user, status='completed', question_count=1,
        )
        self.q = Question.objects.create(
            quiz=self.quiz, stem='备份题目', options=['甲', '乙'], answer='A', explanation='解析',
        )
        self.kp = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='备份知识点')
        QuizAttempt.objects.create(
            quiz=self.quiz, user=self.user, score=1, total=1, correct_rate=1.0,
            answers_detail=[{'question_id': self.q.id, 'selected': 'A', 'is_right': True}],
        )
        WrongQuestion.objects.create(
            user=self.user, question=self.q, quiz=self.quiz, user_answer='B', wrong_count=2
        )
        UserKPMastery.objects.create(user=self.user, kp=self.kp, p_mastery=0.65, attempts=1, correct=1)
        ReviewSchedule.objects.create(
            user=self.user, question=self.q, kp=self.kp,
            due_at=timezone.now() + timedelta(days=1),
        )

    def test_export_then_import_roundtrip_is_idempotent(self):
        r = self.client.get('/api/v1/learning/export/')
        self.assertEqual(r.status_code, 200)
        payload = json.loads(b''.join(r.streaming_content).decode('utf-8'))

        other_client = APIClient()
        other_client.force_authenticate(user=self.other_user)
        imported = other_client.post('/api/v1/learning/import/', payload, format='json')
        self.assertEqual(imported.status_code, 200)
        self.assertTrue(imported.data['imported'])
        c = imported.data['counts']
        self.assertEqual(c['notebooks'], 1)
        self.assertEqual(c['notes'], 1)
        self.assertEqual(c['note_versions'], 1)
        self.assertEqual(c['knowledge_points'], 1)
        self.assertEqual(c['quizzes'], 1)
        self.assertEqual(c['questions'], 1)
        self.assertEqual(c['attempts'], 1)
        self.assertEqual(c['wrong_questions'], 1)
        self.assertEqual(c['mastery'], 1)
        self.assertEqual(c['review_schedule'], 1)

        new_note = Note.objects.get(user=self.other_user, title='备份笔记')
        self.assertEqual(new_note.tags, ['标签A'])
        new_q = Question.objects.get(quiz__user=self.other_user, stem='备份题目')
        attempt = QuizAttempt.objects.get(user=self.other_user, quiz=new_q.quiz)
        self.assertEqual(attempt.answers_detail[0]['question_id'], new_q.id)
        self.assertEqual(WrongQuestion.objects.get(user=self.other_user, question=new_q).wrong_count, 2)
        self.assertEqual(ReviewSchedule.objects.get(user=self.other_user, question=new_q).kp.name, '备份知识点')

        again = other_client.post('/api/v1/learning/import/', payload, format='json')
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.data['already_imported'])
        self.assertEqual(Note.objects.filter(user=self.other_user).count(), 1)

    def test_import_rejects_invalid_version(self):
        r = self.client.post('/api/v1/learning/import/', {'export_version': 99}, format='json')
        self.assertEqual(r.status_code, 400)
