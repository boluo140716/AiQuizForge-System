import re

from django.conf import settings
from django.core.cache import cache
from django.core import mail
from django.test import override_settings

from notes.models import Quiz
from notes.tests import BaseAPITestCase
from users.models import User


def extract_code(message_body: str) -> str:
    match = re.search(r'\b(\d{6})\b', message_body)
    assert match, f'邮件正文未找到 6 位验证码: {message_body}'
    return match.group(1)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AuthTests(BaseAPITestCase):
    def test_register_requires_email_code(self):
        # 不带验证码注册应失败
        response = self.client.post('/api/v1/auth/register/', {
            'username': 'newuser',
            'password': 'newpass123',
            'password2': 'newpass123',
            'email': 'new@example.com',
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username='newuser').exists())

        # 先发送注册验证码（从本地内存邮件里取码）
        response = self.client.post('/api/v1/auth/email-code/', {
            'purpose': 'register',
            'email': 'new@example.com',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        code = extract_code(mail.outbox[-1].body)

        response = self.client.post('/api/v1/auth/register/', {
            'username': 'newuser',
            'password': 'newpass123',
            'password2': 'newpass123',
            'email': 'new@example.com',
            'email_code': code,
        })
        self.assertEqual(response.status_code, 201)
        self.assertIn('username', response.data)
        user = User.objects.get(username='newuser')
        self.assertEqual(user.email, 'new@example.com')

    def test_login_jwt(self):
        url = '/api/v1/auth/login/'
        response = self.client.post(url, {'username': 'testuser', 'password': 'testpass123'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.data)
        # refresh 只写入 httpOnly Cookie，不出现在响应体
        self.assertNotIn('refresh', response.data)
        self.assertIn(settings.AUTH_REFRESH_COOKIE, response.cookies)
        cookie = response.cookies[settings.AUTH_REFRESH_COOKIE]
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['path'], settings.AUTH_REFRESH_COOKIE_PATH)

    def test_login_locks_after_failures(self):
        user = User.objects.create_user(username='lockme', password='rightpass123', email='lock@example.com')
        cache.clear()
        # 重建基线客户端，避免 Base 的登录记录干扰
        self.client.credentials()
        for _ in range(4):
            response = self.client.post('/api/v1/auth/login/', {'username': 'lockme', 'password': 'wrong'})
            self.assertEqual(response.status_code, 401)
        # 第 5 次失败触发锁定
        response = self.client.post('/api/v1/auth/login/', {'username': 'lockme', 'password': 'wrong'})
        self.assertEqual(response.status_code, 429)
        # 锁定期内即使密码正确也不能登录
        response = self.client.post('/api/v1/auth/login/', {'username': 'lockme', 'password': 'rightpass123'})
        self.assertEqual(response.status_code, 429)
        self.assertTrue(User.objects.filter(pk=user.pk).exists())

    def test_token_refresh_rotates_and_blacklists_old(self):
        cookie_name = settings.AUTH_REFRESH_COOKIE
        old_refresh = self.client.cookies[cookie_name].value

        response = self.client.post('/api/v1/auth/token/refresh/', {})
        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.data)
        self.assertNotIn('refresh', response.data)
        new_refresh = self.client.cookies[cookie_name].value
        self.assertNotEqual(old_refresh, new_refresh)

        # 旧 refresh 已被拉黑：手工带回去应 401
        self.client.cookies[cookie_name] = old_refresh
        response = self.client.post('/api/v1/auth/token/refresh/', {})
        self.assertEqual(response.status_code, 401)

    def test_logout_revokes_access_and_refresh(self):
        old_access = self.token
        response = self.client.post('/api/v1/auth/logout/')
        self.assertEqual(response.status_code, 204)
        # 旧 access 立即失效
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {old_access}')
        response = self.client.get('/api/v1/auth/me/')
        self.assertEqual(response.status_code, 401)
        # refresh cookie 已清除
        response = self.client.post('/api/v1/auth/token/refresh/', {})
        self.assertEqual(response.status_code, 401)

    def test_change_password_invalidates_old_tokens(self):
        old_access = self.token
        response = self.client.post('/api/v1/auth/change-password/', {
            'old_password': 'wrong',
            'new_password': 'newpass12345',
            'new_password2': 'newpass12345',
        })
        self.assertEqual(response.status_code, 400)

        response = self.client.post('/api/v1/auth/change-password/', {
            'old_password': 'testpass123',
            'new_password': 'newpass12345',
            'new_password2': 'newpass12345',
        })
        self.assertEqual(response.status_code, 200)

        # 旧 access 因 token_version 变化立即失效
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {old_access}')
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 401)
        # 旧 refresh 失效
        self.assertEqual(self.client.post('/api/v1/auth/token/refresh/', {}).status_code, 401)
        # 新密码可登录
        self.client.credentials()
        response = self.client.post('/api/v1/auth/login/', {
            'username': 'testuser', 'password': 'newpass12345'
        })
        self.assertEqual(response.status_code, 200)

    def test_password_reset_flow(self):
        self.client.credentials()
        response = self.client.post('/api/v1/auth/password-reset/request/', {'email': 'test@example.com'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        code = extract_code(mail.outbox[-1].body)

        response = self.client.post('/api/v1/auth/password-reset/confirm/', {
            'email': 'test@example.com',
            'code': code,
            'new_password': 'resetpass12345',
            'new_password2': 'resetpass12345',
        })
        self.assertEqual(response.status_code, 200)

        response = self.client.post('/api/v1/auth/login/', {
            'username': 'testuser', 'password': 'resetpass12345'
        })
        self.assertEqual(response.status_code, 200)

    def test_get_me(self):
        url = '/api/v1/auth/me/'
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['username'], 'testuser')

    def test_stream_ticket_is_one_time(self):
        quiz = Quiz.objects.create(user=self.user, status='completed')
        response = self.client.post(f'/api/v1/quizzes/{quiz.id}/stream-ticket/')
        self.assertEqual(response.status_code, 200)
        ticket = response.data['ticket']

        # 不带票据 / 旧式 JWT 参数都应 401
        self.assertEqual(self.client.get(f'/api/v1/quizzes/{quiz.id}/stream/').status_code, 401)
        self.assertEqual(
            self.client.get(f'/api/v1/quizzes/{quiz.id}/stream/?token={self.token}').status_code,
            401,
        )

        first = self.client.get(f'/api/v1/quizzes/{quiz.id}/stream/?ticket={ticket}')
        self.assertEqual(first.status_code, 200)
        chunks = b''.join(first.streaming_content)
        self.assertIn(b'data:', chunks)
        # 同一票据不能复用
        second = self.client.get(f'/api/v1/quizzes/{quiz.id}/stream/?ticket={ticket}')
        self.assertEqual(second.status_code, 401)
