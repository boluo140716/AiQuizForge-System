"""个人中心 P1 验证：账号安全字段、登出所有设备、邮箱换绑、正确率精度。"""
import re

from django.core import mail
from django.test import override_settings

from notes.models import Question, Quiz, QuizAttempt
from notes.tests import BaseAPITestCase
from users.models import User


def extract_code(message_body: str) -> str:
    match = re.search(r'\b(\d{6})\b', message_body)
    assert match, f'邮件正文未找到 6 位验证码: {message_body}'
    return match.group(1)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ProfileP1Tests(BaseAPITestCase):
    def test_profile_security_fields_and_rate_precision(self):
        nb = None
        from notes.models import Notebook, Note
        nb = Notebook.objects.create(user=self.user, name='笔记本')
        note = Note.objects.create(user=self.user, notebook=nb, title='笔记', content_md='a', content_plain='a')
        quiz = Quiz.objects.create(user=self.user, note=note, status='completed')
        Question.objects.create(quiz=quiz, stem='题1', options={'A': '1'}, answer='A')
        QuizAttempt.objects.create(user=self.user, quiz=quiz, score=2, total=3, correct_rate=0.67)

        res = self.client.get('/api/v1/auth/profile/')
        overview = self.client.get('/api/v1/learning/overview/')
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.data['last_login'])
        self.assertEqual(res.data['active_sessions'], 1)
        self.assertTrue(res.data['email_verified'])
        self.assertEqual(res.data['avg_correct_rate'], overview.data['avg_correct_rate'])
        # 后端保留 4 位小数，前端按 1 位小数展示（2/3 ≈ 66.7%）
        self.assertAlmostEqual(res.data['avg_correct_rate'] * 100, 66.7, places=1)

    def test_logout_all_invalidates_all_devices(self):
        second = self.client.post('/api/v1/auth/login/', {
            'username': 'testuser', 'password': 'testpass123'
        })
        self.assertEqual(second.status_code, 200)
        access2 = second.data['access']

        res = self.client.post('/api/v1/auth/logout-all/')
        self.assertEqual(res.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.token_version, 1)

        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 401)
        self.assertEqual(self.client.post('/api/v1/auth/token/refresh/', {}).status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access2}')
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 401)

        # 重新登录可用
        self.client.credentials()
        relogin = self.client.post('/api/v1/auth/login/', {
            'username': 'testuser', 'password': 'testpass123'
        })
        self.assertEqual(relogin.status_code, 200)

    def test_change_email_requires_login_code_and_password(self):
        self.client.credentials()
        self.assertEqual(self.client.post(
            '/api/v1/auth/email-code/', {'purpose': 'change_email', 'email': 'new@example.com'}
        ).status_code, 401)
        self.assertEqual(self.client.post(
            '/api/v1/auth/change-email/', {'email': 'new@example.com', 'email_code': '123456', 'password': 'testpass123'}
        ).status_code, 401)

        # 恢复登录态
        login = self.client.post('/api/v1/auth/login/', {
            'username': 'testuser', 'password': 'testpass123'
        })
        self.token = login.data['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.token}')

        # 已注册邮箱不能作为新邮箱
        self.assertEqual(self.client.post(
            '/api/v1/auth/email-code/', {'purpose': 'change_email', 'email': 'other@example.com'}
        ).status_code, 400)

        send = self.client.post('/api/v1/auth/email-code/', {
            'purpose': 'change_email', 'email': 'new@example.com'
        })
        self.assertEqual(send.status_code, 200)
        code = extract_code(mail.outbox[-1].body)
        self.assertIn('更换邮箱', mail.outbox[-1].subject)

        self.assertEqual(self.client.post('/api/v1/auth/change-email/', {
            'email': 'new@example.com', 'email_code': code, 'password': 'wrong'
        }).status_code, 400)
        self.assertEqual(self.client.post('/api/v1/auth/change-email/', {
            'email': 'new@example.com', 'email_code': '000000', 'password': 'testpass123'
        }).status_code, 400)

        ok = self.client.post('/api/v1/auth/change-email/', {
            'email': 'new@example.com', 'email_code': code, 'password': 'testpass123'
        })
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data['email'], 'new@example.com')
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'new@example.com')
        # 换绑邮箱不吊销当前令牌
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 200)
