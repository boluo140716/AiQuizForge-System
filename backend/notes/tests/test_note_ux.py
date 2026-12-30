import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile

from notes.tests import BaseAPITestCase
from notes.models import Notebook, Note, NoteVersion


class NoteUXTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='默认本', user=self.user)

    def test_tags_normalized_and_limited(self):
        r = self.client.post('/api/v1/notes/', {
            'title': '标签测试', 'content_md': '正文', 'notebook': self.nb.id,
            'tags': [' Python ', 'python', '', 'Django'],
        }, format='json')
        self.assertEqual(r.status_code, 201)
        note = Note.objects.get(user=self.user, title='标签测试')
        self.assertEqual(note.tags, ['Python', 'Django'])

        too_long = self.client.post('/api/v1/notes/', {
            'title': '超长标签', 'content_md': '正文', 'notebook': self.nb.id,
            'tags': ['x' * 21],
        }, format='json')
        self.assertEqual(too_long.status_code, 400)

        too_many = self.client.post('/api/v1/notes/', {
            'title': '超多标签', 'content_md': '正文', 'notebook': self.nb.id,
            'tags': [f't{i}' for i in range(11)],
        }, format='json')
        self.assertEqual(too_many.status_code, 400)

    def test_tag_filter_and_tag_list(self):
        Note.objects.create(title='A', content_md='a', content_plain='a',
                            notebook=self.nb, user=self.user, tags=['Python'])
        Note.objects.create(title='B', content_md='b', content_plain='b',
                            notebook=self.nb, user=self.user, tags=['Django'])
        r = self.client.get('/api/v1/notes/?tag=Python')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['count'], 1)
        self.assertEqual(r.data['results'][0]['title'], 'A')
        tags = self.client.get('/api/v1/notes/tags/')
        self.assertEqual(tags.status_code, 200)
        names = {t['name'] for t in tags.data['tags']}
        self.assertEqual(names, {'Python', 'Django'})

    def test_search_snippet_highlights(self):
        Note.objects.create(
            title='搜索测试', content_md='x', content_plain='前面的内容 矩阵乘法不满足交换律 后面的内容',
            notebook=self.nb, user=self.user,
        )
        r = self.client.get('/api/v1/notes/?search=矩阵乘法')
        self.assertEqual(r.status_code, 200)
        snippet = r.data['results'][0]['snippet']
        self.assertIn('<mark>矩阵乘法</mark>', snippet)

    def test_pin_and_ordering(self):
        n1 = Note.objects.create(title='AAA', content_md='a', content_plain='a',
                                 notebook=self.nb, user=self.user)
        n2 = Note.objects.create(title='BBB', content_md='b', content_plain='b',
                                 notebook=self.nb, user=self.user)
        r = self.client.patch(f'/api/v1/notes/{n1.id}/', {'is_pinned': True}, format='json')
        self.assertEqual(r.status_code, 200)
        listing = self.client.get('/api/v1/notes/')
        self.assertEqual(listing.data['results'][0]['id'], n1.id)
        by_title = self.client.get('/api/v1/notes/?ordering=title')
        self.assertEqual([x['title'] for x in by_title.data['results']], ['AAA', 'BBB'])

    def test_bulk_move_tag_delete(self):
        nb2 = Notebook.objects.create(name='目标本', user=self.user)
        n1 = Note.objects.create(title='N1', content_md='a', content_plain='a',
                                 notebook=self.nb, user=self.user, tags=['x'])
        n2 = Note.objects.create(title='N2', content_md='b', content_plain='b',
                                 notebook=self.nb, user=self.user)
        r = self.client.post('/api/v1/notes/bulk-move/', {'ids': [n1.id, n2.id], 'notebook': nb2.id}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['updated'], 2)
        self.assertEqual(Note.objects.filter(notebook=nb2).count(), 2)

        r = self.client.post('/api/v1/notes/bulk-tag/', {'ids': [n1.id, n2.id], 'tags': ['新标签']}, format='json')
        self.assertEqual(r.status_code, 200)
        n1.refresh_from_db()
        self.assertEqual(n1.tags, ['x', '新标签'])

        r = self.client.post('/api/v1/notes/bulk-delete/', {'ids': [n1.id, n2.id]}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Note.objects.filter(user=self.user).count(), 0)

    def test_versions_created_and_restored(self):
        r = self.client.post('/api/v1/notes/', {
            'title': '版本测试', 'content_md': '第一版', 'notebook': self.nb.id,
        }, format='json')
        note_id = Note.objects.get(user=self.user, title='版本测试').id
        self.client.put(f'/api/v1/notes/{note_id}/', {
            'title': '版本测试', 'content_md': '第二版', 'notebook': self.nb.id, 'tags': [],
        }, format='json')
        note = Note.objects.get(id=note_id)
        self.assertEqual(note.versions.count(), 1)
        self.assertEqual(note.versions.first().content_md, '第一版')

        # 只改置顶不产生版本
        self.client.patch(f'/api/v1/notes/{note_id}/', {'is_pinned': True}, format='json')
        self.assertEqual(note.versions.count(), 1)

        vid = note.versions.first().id
        r = self.client.post(f'/api/v1/notes/{note_id}/versions/{vid}/restore/')
        self.assertEqual(r.status_code, 200)
        note.refresh_from_db()
        self.assertEqual(note.content_md, '第一版')
        self.assertEqual(note.versions.count(), 2)  # 恢复前把第二版也存了一份

    def test_upload_image_validation(self):
        img = SimpleUploadedFile('a.png', b'\x89PNG\r\n\x1a\n' + b'0' * 20, content_type='image/png')
        r = self.client.post('/api/v1/notes/upload-image/', {'image': img}, format='multipart')
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.data['url'].startswith('/media/note_images/'))
        bad = SimpleUploadedFile('a.exe', b'xx', content_type='application/octet-stream')
        r = self.client.post('/api/v1/notes/upload-image/', {'image': bad}, format='multipart')
        self.assertEqual(r.status_code, 400)

    def test_notebook_rename_and_reorder(self):
        nb2 = Notebook.objects.create(name='本二', user=self.user)
        r = self.client.patch(f'/api/v1/notebooks/{self.nb.id}/', {'name': '改名本'}, format='json')
        self.assertEqual(r.status_code, 200)
        r = self.client.post('/api/v1/notebooks/reorder/', {'ids': [nb2.id, self.nb.id]}, format='json')
        self.assertEqual(r.status_code, 200)
        names = [nb.name for nb in Notebook.objects.filter(user=self.user)]
        self.assertEqual(names, ['本二', '改名本'])
        # 列表接口也必须按新顺序返回（曾因 get_queryset 写死 -created_at 导致重排不生效）
        r = self.client.get('/api/v1/notebooks/')
        rows = r.data['results'] if isinstance(r.data, dict) else r.data
        self.assertEqual([nb['name'] for nb in rows], ['本二', '改名本'])
        # 新建笔记本排到末尾
        r = self.client.post('/api/v1/notebooks/', {'name': '新本'}, format='json')
        self.assertEqual(r.status_code, 201)
        r = self.client.get('/api/v1/notebooks/')
        rows = r.data['results'] if isinstance(r.data, dict) else r.data
        self.assertEqual([nb['name'] for nb in rows], ['本二', '改名本', '新本'])

    def test_export_notes_zip(self):
        Note.objects.create(title='导出A', content_md='# A 内容', content_plain='A 内容',
                            notebook=self.nb, user=self.user)
        r = self.client.get('/api/v1/io/export-notes/')
        self.assertEqual(r.status_code, 200)
        zf = zipfile.ZipFile(io.BytesIO(r.content))
        names = zf.namelist()
        self.assertIn('manifest.json', names)
        note_path = next(n for n in names if n.endswith('/导出A.md'))
        self.assertIn('A 内容', zf.read(note_path).decode('utf-8'))

    def test_import_limits_and_duplicate_rename(self):
        up = SimpleUploadedFile('重复.md', '# 一'.encode('utf-8'), content_type='text/markdown')
        self.client.post('/api/v1/io/import/', {'files': [up], 'notebook_id': self.nb.id}, format='multipart')
        up2 = SimpleUploadedFile('重复.md', '# 二'.encode('utf-8'), content_type='text/markdown')
        r = self.client.post('/api/v1/io/import/', {'files': [up2], 'notebook_id': self.nb.id}, format='multipart')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['renamed'], 1)
        self.assertTrue(Note.objects.filter(user=self.user, title='重复 (2)').exists())
