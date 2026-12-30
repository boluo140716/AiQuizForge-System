"""个人中心 P0 修复验证：统计口径对齐、资料更新并发安全、头像真实内容校验。"""
import io
import os
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from notes.models import (
    Notebook,
    Note,
    Question,
    Quiz,
    QuizAttempt,
    WrongQuestion,
)
from notes.tests import BaseAPITestCase
from users.models import User


def _image_bytes(fmt='PNG', size=(8, 8)):
    buf = io.BytesIO()
    Image.new('RGB', size, (220, 40, 40)).save(buf, format=fmt)
    return buf.getvalue()


class ProfileP0Tests(BaseAPITestCase):
    def test_profile_stats_aligned_with_overview_and_wrong_list(self):
        nb = Notebook.objects.create(user=self.user, name='正常本')
        note = Note.objects.create(user=self.user, notebook=nb, title='正常笔记', content_md='a', content_plain='a')
        quiz = Quiz.objects.create(user=self.user, note=note, status='completed')
        q = Question.objects.create(quiz=quiz, stem='正式题', options={'A': '1', 'B': '2'}, answer='A')
        QuizAttempt.objects.create(user=self.user, quiz=quiz, score=4, total=5, correct_rate=0.8)
        WrongQuestion.objects.create(user=self.user, question=q, quiz=quiz, user_answer='B')

        # 临时练习卷：不应计入总测验数与平均正确率
        practice = Quiz.objects.create(user=self.user, note=note, status='completed', is_practice=True)
        pq = Question.objects.create(quiz=practice, stem='练习题', options={'A': '1', 'B': '2'}, answer='A')
        QuizAttempt.objects.create(user=self.user, quiz=practice, score=1, total=5, correct_rate=0.2)
        WrongQuestion.objects.create(user=self.user, question=pq, quiz=practice, user_answer='B')

        # 回收站笔记与笔记本：笔记数、错题数须排除
        deleted_note = Note.objects.create(user=self.user, notebook=nb, title='回收站笔记',
                                           content_md='a', content_plain='a', is_deleted=True)
        dq = Quiz.objects.create(user=self.user, note=deleted_note, status='completed')
        dquestion = Question.objects.create(quiz=dq, stem='回收站题', options={'A': '1'}, answer='A')
        WrongQuestion.objects.create(user=self.user, question=dquestion, quiz=dq, user_answer='')

        deleted_nb = Notebook.objects.create(user=self.user, name='回收站本', is_deleted=True)
        nb_note = Note.objects.create(user=self.user, notebook=deleted_nb, title='软删本里的笔记',
                                      content_md='a', content_plain='a')
        nq = Quiz.objects.create(user=self.user, note=nb_note, status='completed')
        nquestion = Question.objects.create(quiz=nq, stem='软删本题', options={'A': '1'}, answer='A')
        WrongQuestion.objects.create(user=self.user, question=nquestion, quiz=nq, user_answer='')

        profile_res = self.client.get('/api/v1/auth/profile/')
        overview_res = self.client.get('/api/v1/learning/overview/')
        wrong_res = self.client.get('/api/v1/wrong-questions/list/')
        self.assertEqual(profile_res.status_code, 200)
        self.assertEqual(overview_res.status_code, 200)
        self.assertEqual(wrong_res.status_code, 200)

        self.assertEqual(profile_res.data['total_notes'], 1)
        self.assertEqual(profile_res.data['total_quizzes'], overview_res.data['total_quizzes'])
        self.assertEqual(profile_res.data['avg_correct_rate'], overview_res.data['avg_correct_rate'])
        self.assertEqual(profile_res.data['avg_correct_rate'], 0.8)
        self.assertEqual(profile_res.data['total_wrong_questions'], wrong_res.data['stats']['total'])
        self.assertEqual(profile_res.data['total_wrong_questions'], 2)

    def test_me_patch_uses_row_lock_and_update_fields(self):
        original_save = User.save
        original_tv = self.user.token_version

        def concurrent_bump(instance, *args, **kwargs):
            # 模拟另一请求在本次资料保存前自增 token_version
            User.objects.filter(pk=instance.pk).update(token_version=instance.token_version + 1)
            return original_save(instance, *args, **kwargs)

        with patch.object(User, 'save', autospec=True, side_effect=concurrent_bump):
            response = self.client.patch(
                '/api/v1/auth/me/',
                {'display_name': '  新昵称  '},
                format='json',
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['display_name'], '新昵称')
        self.user.refresh_from_db()
        self.assertEqual(self.user.display_name, '新昵称')
        # 并发自增的 token_version 未被全字段写覆盖
        self.assertEqual(self.user.token_version, original_tv + 1)
        # 原令牌现已失效，证明吊销状态未被回滚
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 401)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='qf-avatar-test-'))
    def test_avatar_content_validation_cleanup_and_removal(self):
        fake = SimpleUploadedFile('fake.png', b'not an image at all', content_type='image/png')
        response = self.client.patch('/api/v1/auth/me/', {'avatar': fake}, format='multipart')
        self.assertEqual(response.status_code, 400)
        self.assertIn('avatar', response.data)

        mismatch = SimpleUploadedFile('fake.png', _image_bytes('JPEG'), content_type='image/png')
        response = self.client.patch('/api/v1/auth/me/', {'avatar': mismatch}, format='multipart')
        self.assertEqual(response.status_code, 400)
        self.assertIn('扩展名不一致', str(response.data['avatar'][0]))

        oversized = SimpleUploadedFile('big.png', _image_bytes('PNG', (5000, 10)), content_type='image/png')
        response = self.client.patch('/api/v1/auth/me/', {'avatar': oversized}, format='multipart')
        self.assertEqual(response.status_code, 400)
        self.assertIn('4096', str(response.data['avatar'][0]))

        first = SimpleUploadedFile('first.png', _image_bytes('PNG'), content_type='image/png')
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch('/api/v1/auth/me/', {'avatar': first}, format='multipart')
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        first_name = self.user.avatar.name
        self.assertTrue(first_name)
        first_path = self.user.avatar.path
        self.assertTrue(os.path.exists(first_path))

        second = SimpleUploadedFile('second.png', _image_bytes('PNG', (10, 10)), content_type='image/png')
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch('/api/v1/auth/me/', {'avatar': second}, format='multipart')
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.avatar.name, first_name)
        self.assertFalse(os.path.exists(first_path), '替换头像后旧文件应被清理')

        second_path = self.user.avatar.path
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch('/api/v1/auth/me/', {'avatar': None}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['avatar'])
        self.assertFalse(os.path.exists(second_path), '移除头像后文件应被清理')
