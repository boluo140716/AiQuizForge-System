import json
from notes.tests import BaseAPITestCase
from notes.models import Notebook, Note


class NotebookTests(BaseAPITestCase):
    def test_create_notebook(self):
        # 测试创建笔记本接口
        response=self.client.post('/api/v1/notebooks/',{'name':'学习笔记'})
        self.assertEqual(response.status_code,201)
        self.assertEqual(Notebook.objects.count(),1)
        self.assertEqual(Notebook.objects.first().user,self.user)


    def test_list_only_own_notebooks(self):
        # 测试列出用户自己的笔记本接口
        Notebook.objects.create(name='别人的笔记本',user=self.other_user)
        response=self.client.get('/api/v1/notebooks/')
        results = response.data.get('results', response.data)
        self.assertEqual(len(results),0)

    def test_recreate_same_name_after_soft_delete(self):
        """删除笔记本后可以重新创建同名笔记本（软删除行不应触发唯一冲突）"""
        nb = Notebook.objects.create(name='高数', user=self.user)
        r = self.client.delete(f'/api/v1/notebooks/{nb.id}/')
        self.assertEqual(r.status_code, 204)
        r = self.client.post('/api/v1/notebooks/', {'name': '高数'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertTrue(Notebook.objects.filter(user=self.user, name='高数').exists())
        self.assertEqual(Notebook.all_objects.filter(user=self.user, name='高数').count(), 2)

class NoteTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.notebook = Notebook.objects.create(name='测试本', user=self.user)

    def test_create_note_auto_plain_text(self):
        """创建笔记时自动提取纯文本"""
        response = self.client.post(
            '/api/v1/notes/',
            json.dumps({
                'title': '测试笔记',
                'content_md': '# 标题\n内容段落',
                'notebook': self.notebook.id,
                'tags': ['test']
            }),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 201)
        note = Note.objects.first()
        self.assertIn('内容段落', note.content_plain)
        self.assertNotIn('#', note.content_plain)

    def test_other_user_cannot_see_my_note(self):
        """另一个用户不能看到我的笔记"""
        note = Note.objects.create(
            title='我的笔记', content_md='...',
            notebook=self.notebook, user=self.user
        )
        # 切换客户端为other_user
        other_client = self.client_class()
        response = other_client.post('/api/v1/auth/login/', {
            'username': 'otheruser', 'password': 'otherpass123'
        })
        token = response.data['access']
        other_client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        # 尝试获取不是我创建的笔记详情，应返回404
        response = other_client.get(f'/api/v1/notes/{note.id}/')
        self.assertEqual(response.status_code, 404)

    def test_cannot_create_note_in_others_notebook(self):
        """不能把他人的笔记本 id 填进自己的笔记（越权防护）"""
        other_nb = Notebook.objects.create(name='他人本', user=self.other_user)
        r = self.client.post('/api/v1/notes/', {
            'title': '越权笔记', 'content_md': '正文', 'notebook': other_nb.id
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Note.all_objects.filter(title='越权笔记').exists())

    def test_cannot_move_note_into_others_notebook(self):
        """不能把已有笔记 PATCH 到他人的笔记本"""
        own_note = Note.objects.create(
            title='我的笔记', content_md='正文', content_plain='正文',
            notebook=self.notebook, user=self.user,
        )
        other_nb = Notebook.objects.create(name='他人本', user=self.other_user)
        r = self.client.patch(f'/api/v1/notes/{own_note.id}/',
                              {'notebook': other_nb.id}, format='json')
        self.assertEqual(r.status_code, 400)
        own_note.refresh_from_db()
        self.assertEqual(own_note.notebook_id, self.notebook.id)
