"""自定义 JWT 认证：校验令牌版本号与已登出的 access 令牌。"""
import logging

from django.core.cache import cache
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from .security import revoked_access_key

logger = logging.getLogger(__name__)


class VersionedJWTAuthentication(JWTAuthentication):
    """在 simplejwt 默认校验之外，再检查：

    1. 令牌中的 ``tv`` 与用户当前 ``token_version`` 一致；改密/重置密码会自增，
       使该用户之前签发的所有 access / refresh 立即失效。
    2. access 的 jti 未被主动吊销（登出时写入缓存，TTL 至令牌过期）。
    """

    def get_user(self, validated_token):
        user = super().get_user(validated_token)

        token_version = validated_token.get('tv')
        if token_version is None or int(token_version) != int(getattr(user, 'token_version', 0)):
            raise AuthenticationFailed('登录状态已失效，请重新登录', code='token_revoked')

        jti = validated_token.get('jti')
        if jti:
            try:
                if cache.get(revoked_access_key(jti)):
                    raise AuthenticationFailed('登录状态已失效，请重新登录', code='token_revoked')
            except AuthenticationFailed:
                raise
            except Exception:
                # 缓存不可用时退化为仅靠 token_version 校验，不阻塞已认证用户
                logger.warning('检查 access 吊销状态失败，已跳过', exc_info=True)

        return user
