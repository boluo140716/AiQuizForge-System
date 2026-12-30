import json

from notes.tests import BaseAPITestCase
from notes.models import Notebook, Note


class TrashTests(BaseAPITestCase):
    """软删除与回收站：删除不再丢失数据，可恢复、可彻底删除。"""

    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='回收站本', user=self.user)
        self.note = Note.objects.create(
            title='笔记A', content_md='# 标题\n正文内容' * 5,
            content_plain='标题 正文内容' * 5,
            notebook=self.nb, user=self.user,
        )

    def test_delete_note_is_soft(self):
        r = self.client.delete(f'/api/v1/notes/{self.note.id}/')
        self.assertEqual(r.status_code, 204)
        self.assertEqual(Note.objects.filter(id=self.note.id).count(), 0)
        self.assertTrue(Note.all_objects.filter(id=self.note.id, is_deleted=True).exists())

    def test_trash_lists_deleted_note_and_restore(self):
        self.client.delete(f'/api/v1/notes/{self.note.id}/')
        r = self.client.get('/api/v1/trash/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data['notes']), 1)
        restore = self.client.post(f'/api/v1/trash/notes/{self.note.id}/')
        self.assertEqual(restore.status_code, 200)
        self.assertEqual(Note.objects.filter(id=self.note.id).count(), 1)

    def test_delete_notebook_moves_notes_to_trash_and_restores_together(self):
        r = self.client.delete(f'/api/v1/notebooks/{self.nb.id}/')
        self.assertEqual(r.status_code, 204)
        self.assertEqual(Note.objects.filter(id=self.note.id).count(), 0)

        trash = self.client.get('/api/v1/trash/')
        self.assertEqual(len(trash.data['notebooks']), 1)
        self.assertEqual(trash.data['notebooks'][0]['note_count'], 1)

        self.client.post(f'/api/v1/trash/notebooks/{self.nb.id}/')
        self.assertEqual(Notebook.objects.filter(id=self.nb.id).count(), 1)
        self.assertEqual(Note.objects.filter(id=self.note.id).count(), 1)

    def test_purge_note_permanently(self):
        self.client.delete(f'/api/v1/notes/{self.note.id}/')
        r = self.client.delete(f'/api/v1/trash/notes/{self.note.id}/')
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Note.all_objects.filter(id=self.note.id).exists())

    def test_cannot_touch_others_trash(self):
        other_nb = Notebook.objects.create(name='他人本', user=self.other_user)
        other_note = Note.objects.create(
            title='他人笔记', content_md='x' * 30, content_plain='x' * 30,
            notebook=other_nb, user=self.other_user,
        )
        other_note.is_deleted = True
        other_note.save(update_fields=['is_deleted'])

        r = self.client.post(f'/api/v1/trash/notes/{other_note.id}/')
        self.assertEqual(r.status_code, 404)
        self.assertTrue(Note.all_objects.filter(id=other_note.id, is_deleted=True).exists())


    def test_restore_note_under_deleted_notebook_rejected(self):
        """所属笔记本仍在回收站时，不能单独恢复其中的笔记"""
        self.client.delete(f'/api/v1/notebooks/{self.nb.id}/')
        r = self.client.post(f'/api/v1/trash/notes/{self.note.id}/')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Note.objects.filter(id=self.note.id).exists())

    def test_restore_notebook_name_conflict_rejected(self):
        """回收站里的笔记本与现有同名笔记本冲突时，给出 400 而不是 500"""
        self.client.delete(f'/api/v1/notebooks/{self.nb.id}/')
        Notebook.objects.create(name='回收站本', user=self.user)
        r = self.client.post(f'/api/v1/trash/notebooks/{self.nb.id}/')
        self.assertEqual(r.status_code, 400)
        self.assertTrue(Notebook.all_objects.filter(id=self.nb.id, is_deleted=True).exists())
