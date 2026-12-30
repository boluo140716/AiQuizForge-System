"""认证安全辅助：客户端 IP、限流、登录锁定、邮箱验证码、Cookie 与令牌吊销。"""
import hmac
import logging
import secrets
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from rest_framework.throttling import SimpleRateThrottle

logger = logging.getLogger(__name__)

# 登录失败锁定
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 15 * 60

# 邮箱验证码
EMAIL_CODE_TTL = 10 * 60
EMAIL_CODE_COOLDOWN = 60
EMAIL_CODE_MAX_ATTEMPTS = 5


# ---------- 客户端 IP 与限流 ----------

def client_ip(request) -> str:
    """取真实客户端 IP：nginx 会把 $remote_addr 追加到 X-Forwarded-For 末尾。"""
    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if xff:
        return xff.split(',')[-1].strip()
    return request.META.get('REMOTE_ADDR', '') or 'unknown'


class ClientIPRateThrottle(SimpleRateThrottle):
    """按客户端 IP 限流的基类，scope 由子类指定。"""

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': client_ip(request)}


class UserRateThrottle(SimpleRateThrottle):
    """已登录用户按 user_id 限流，匿名时退回 IP。"""

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            ident = f'user-{request.user.pk}'
        else:
            ident = client_ip(request)
        return self.cache_format % {'scope': self.scope, 'ident': ident}


class LoginRateThrottle(ClientIPRateThrottle):
    scope = 'login'


class RegisterRateThrottle(ClientIPRateThrottle):
    scope = 'register'


class EmailCodeRateThrottle(ClientIPRateThrottle):
    scope = 'email_code'


class PasswordResetRateThrottle(ClientIPRateThrottle):
    scope = 'password_reset'


class TokenRefreshRateThrottle(ClientIPRateThrottle):
    scope = 'token_refresh'


class ChangePasswordRateThrottle(UserRateThrottle):
    scope = 'change_password'


class StreamTicketRateThrottle(UserRateThrottle):
    scope = 'stream_ticket'


# ---------- 登录失败锁定 ----------

def _login_fail_key(username: str) -> str:
    return f'auth:login:fail:{username.lower()}'


def _login_lock_key(username: str) -> str:
    return f'auth:login:lock:{username.lower()}'


def login_lock_remaining(username: str) -> int:
    """账号处于锁定时返回剩余秒数，否则返回 0。"""
    if not username:
        return 0
    if not cache.get(_login_lock_key(username)):
        return 0
    try:
        ttl = cache.ttl(_login_lock_key(username))
    except Exception:
        ttl = None
    return int(ttl) if ttl and ttl > 0 else LOGIN_LOCK_SECONDS


def register_login_failure(username: str) -> int:
    """记录一次登录失败；达到阈值后锁定账号 15 分钟，返回当前失败次数。"""
    fail_key = _login_fail_key(username)
    if cache.add(fail_key, 1, LOGIN_LOCK_SECONDS):
        count = 1
    else:
        try:
            count = cache.incr(fail_key)
        except ValueError:
            cache.set(fail_key, 1, LOGIN_LOCK_SECONDS)
            count = 1
    if count >= LOGIN_MAX_FAILURES:
        cache.set(_login_lock_key(username), 1, LOGIN_LOCK_SECONDS)
        cache.delete(fail_key)
    return count


def clear_login_failures(username: str) -> None:
    if not username:
        return
    cache.delete_many([_login_fail_key(username), _login_lock_key(username)])


# ---------- 邮箱验证码 ----------

def _code_key(purpose: str, email: str) -> str:
    return f'auth:email-code:{purpose}:{email.lower()}'


def _code_attempt_key(purpose: str, email: str) -> str:
    return f'auth:email-code-attempts:{purpose}:{email.lower()}'


def _code_cooldown_key(purpose: str, email: str) -> str:
    return f'auth:email-code-cooldown:{purpose}:{email.lower()}'


def send_verification_code(purpose: str, email: str):
    """生成并发送 6 位邮箱验证码。返回 (ok, message)。"""
    email = email.strip().lower()
    cooldown_key = _code_cooldown_key(purpose, email)
    if not cache.add(cooldown_key, 1, EMAIL_CODE_COOLDOWN):
        return False, '验证码发送过于频繁，请 1 分钟后再试'

    code = f'{secrets.randbelow(1000000):06d}'
    cache.set(_code_key(purpose, email), code, EMAIL_CODE_TTL)
    cache.delete(_code_attempt_key(purpose, email))

    if purpose == 'register':
        subject = 'QuizForge 注册验证码'
    elif purpose == 'change_email':
        subject = 'QuizForge 更换邮箱验证码'
    else:
        subject = 'QuizForge 重置密码验证码'
    body = (
        f'你的验证码是 {code}，{EMAIL_CODE_TTL // 60} 分钟内有效。\n'
        '如果这不是你本人的操作，请忽略本邮件。'
    )
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [email], fail_silently=False)
    except Exception:
        logger.exception('验证码邮件发送失败: purpose=%s', purpose)
        cache.delete_many([cooldown_key, _code_key(purpose, email)])
        return False, '验证码发送失败，请稍后重试'
    return True, ''


def verify_email_code(purpose: str, email: str, code: str):
    """校验邮箱验证码，成功后立即作废。返回 (ok, message)。"""
    email = (email or '').strip().lower()
    code = (code or '').strip()
    key = _code_key(purpose, email)
    expected = cache.get(key)
    if not expected:
        return False, '验证码不存在或已过期，请重新获取'
    if not code:
        return False, '请输入验证码'

    attempt_key = _code_attempt_key(purpose, email)
    cache.add(attempt_key, 0, EMAIL_CODE_TTL)

    if not hmac.compare_digest(str(expected), code):
        try:
            attempts = cache.incr(attempt_key)
        except ValueError:
            attempts = 1
            cache.set(attempt_key, attempts, EMAIL_CODE_TTL)
        if attempts >= EMAIL_CODE_MAX_ATTEMPTS:
            cache.delete_many([key, attempt_key])
            return False, '验证码错误次数过多，请重新获取'
        return False, '验证码错误'

    cache.delete_many([key, attempt_key])
    return True, ''


# ---------- Refresh Cookie ----------

def set_refresh_cookie(response, refresh_token: str) -> None:
    response.set_cookie(
        settings.AUTH_REFRESH_COOKIE,
        refresh_token,
        max_age=int(settings.SIMPLE_JWT['REFRESH_TOKEN_LIFETIME'].total_seconds()),
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite='Lax',
        path=settings.AUTH_REFRESH_COOKIE_PATH,
    )


def clear_refresh_cookie(response) -> None:
    response.delete_cookie(
        settings.AUTH_REFRESH_COOKIE,
        path=settings.AUTH_REFRESH_COOKIE_PATH,
    )


# ---------- 令牌吊销 ----------

def revoked_access_key(jti: str) -> str:
    return f'auth:revoked-access:{jti}'


def revoke_current_access(request) -> None:
    """把当前请求的 access 令牌加入缓存黑名单，TTL 为令牌剩余寿命。"""
    token = getattr(request, 'auth', None)
    payload = getattr(token, 'payload', None)
    if not payload:
        return
    jti = payload.get('jti')
    exp = payload.get('exp')
    if not jti or not exp:
        return
    ttl = int(exp - datetime.now(tz=dt_timezone.utc).timestamp())
    if ttl > 0:
        cache.set(revoked_access_key(jti), 1, ttl)


def revoke_all_user_tokens(user) -> None:
    """把用户所有仍登记的 refresh 令牌加入黑名单（配合 token_version 立即失效）。"""
    from rest_framework_simplejwt.token_blacklist.models import (
        BlacklistedToken,
        OutstandingToken,
    )

    for token in OutstandingToken.objects.filter(user=user).iterator():
        BlacklistedToken.objects.get_or_create(token=token)
