from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email as django_validate_email
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from notes.models import Note, QuizAttempt, WrongQuestion
from .models import User
from .security import (
    ChangePasswordRateThrottle,
    EmailCodeRateThrottle,
    LOGIN_MAX_FAILURES,
    LoginRateThrottle,
    PasswordResetRateThrottle,
    RegisterRateThrottle,
    TokenRefreshRateThrottle,
    clear_login_failures,
    clear_refresh_cookie,
    login_lock_remaining,
    register_login_failure,
    revoke_all_user_tokens,
    revoke_current_access,
    send_verification_code,
    set_refresh_cookie,
    verify_email_code,
)
from .serializers import (
    ProfileUpdateSerializer,
    RegisterSerializer,
    UserProfileSerializer,
    UserSerializer,
    VersionedTokenObtainPairSerializer,
)


def _password_error_response(exc):
    return Response({'detail': '；'.join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)


def _validate_new_password(password, user):
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        return _password_error_response(exc)
    return None


class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()  # 注册视图，允许匿名用户访问
    permission_classes = (permissions.AllowAny,)  # 允许匿名用户访问
    serializer_class = RegisterSerializer  # 使用自定义的注册序列化器
    throttle_classes = [RegisterRateThrottle]


class SendEmailCodeView(APIView):
    """发送邮箱验证码：purpose=register（注册）/ reset（找回密码）/ change_email（换绑）。"""

    permission_classes = (permissions.AllowAny,)
    throttle_classes = [EmailCodeRateThrottle]

    def post(self, request):
        purpose = str(request.data.get('purpose', '')).strip().lower()
        email = str(request.data.get('email', '')).strip().lower()
        if purpose not in ('register', 'reset', 'change_email'):
            return Response({'detail': '不支持的验证码用途'}, status=status.HTTP_400_BAD_REQUEST)
        if purpose == 'change_email' and not request.user.is_authenticated:
            return Response({'detail': '请先登录'}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            django_validate_email(email)
        except DjangoValidationError:
            return Response({'detail': '邮箱格式不正确'}, status=status.HTTP_400_BAD_REQUEST)

        exists = User.objects.filter(email__iexact=email).exists()
        if purpose in ('register', 'change_email') and exists:
            return Response({'detail': '该邮箱已注册'}, status=status.HTTP_400_BAD_REQUEST)
        if purpose == 'reset' and not exists:
            # 不暴露邮箱是否已注册
            return Response({'detail': '如果该邮箱已注册，验证码已发送，请查收邮件'})

        ok, message = send_verification_code(purpose, email)
        if not ok:
            code = status.HTTP_429_TOO_MANY_REQUESTS if '频繁' in message else status.HTTP_500_INTERNAL_SERVER_ERROR
            return Response({'detail': message}, status=code)
        return Response({'detail': '验证码已发送，10 分钟内有效'})


class LoginView(TokenObtainPairView):
    """登录：连续失败 5 次锁定 15 分钟；refresh 只写入 httpOnly Cookie。"""

    serializer_class = VersionedTokenObtainPairSerializer
    throttle_classes = [LoginRateThrottle]

    def post(self, request, *args, **kwargs):
        username = str(request.data.get('username', '')).strip()
        if username:
            remaining = login_lock_remaining(username)
            if remaining:
                minutes = max(1, (remaining + 59) // 60)
                return Response(
                    {'detail': f'登录失败次数过多，请 {minutes} 分钟后再试'},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
        try:
            response = super().post(request, *args, **kwargs)
        except AuthenticationFailed:
            if username:
                count = register_login_failure(username)
                if count >= LOGIN_MAX_FAILURES:
                    return Response(
                        {'detail': '登录失败次数过多，请 15 分钟后再试'},
                        status=status.HTTP_429_TOO_MANY_REQUESTS,
                    )
            raise AuthenticationFailed('用户名或密码错误')

        if username:
            clear_login_failures(username)
        refresh = response.data.pop('refresh', None)
        if refresh:
            set_refresh_cookie(response, refresh)
        return response


class CookieTokenRefreshView(TokenRefreshView):
    """从 httpOnly Cookie 读取 refresh，轮换后写回新 Cookie，响应体只给 access。"""

    throttle_classes = [TokenRefreshRateThrottle]

    def post(self, request, *args, **kwargs):
        raw_refresh = request.COOKIES.get(settings.AUTH_REFRESH_COOKIE)
        if not raw_refresh:
            return Response(
                {'detail': '登录状态已失效，请重新登录'},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        serializer = self.get_serializer(data={'refresh': raw_refresh})
        try:
            serializer.is_valid(raise_exception=True)
        except (AuthenticationFailed, TokenError):
            response = Response(
                {'detail': '登录状态已失效，请重新登录'},
                status=status.HTTP_401_UNAUTHORIZED,
            )
            clear_refresh_cookie(response)
            return response

        data = dict(serializer.validated_data)
        new_refresh = data.pop('refresh', None)
        response = Response(data)
        if new_refresh:
            set_refresh_cookie(response, new_refresh)
        return response


class LogoutView(APIView):
    """登出：吊销当前 access 与 refresh，并清除 Cookie（幂等）。"""

    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        revoke_current_access(request)
        raw_refresh = request.COOKIES.get(settings.AUTH_REFRESH_COOKIE) or request.data.get('refresh')
        if raw_refresh:
            try:
                token = RefreshToken(raw_refresh)
                if str(token.get('user_id')) == str(request.user.pk):
                    token.blacklist()
            except TokenError:
                pass
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_refresh_cookie(response)
        return response


class ChangePasswordView(APIView):
    """登录后修改密码：校验原密码，成功后旧令牌全部失效。"""

    permission_classes = (permissions.IsAuthenticated,)
    throttle_classes = [ChangePasswordRateThrottle]

    def post(self, request):
        old_password = request.data.get('old_password') or ''
        new_password = request.data.get('new_password') or ''
        new_password2 = request.data.get('new_password2') or ''

        if not request.user.check_password(old_password):
            return Response({'detail': '原密码不正确'}, status=status.HTTP_400_BAD_REQUEST)
        if not new_password:
            return Response({'detail': '请输入新密码'}, status=status.HTTP_400_BAD_REQUEST)
        if new_password != new_password2:
            return Response({'detail': '两次输入的新密码不一致'}, status=status.HTTP_400_BAD_REQUEST)
        if old_password == new_password:
            return Response({'detail': '新密码不能与原密码相同'}, status=status.HTTP_400_BAD_REQUEST)
        error = _validate_new_password(new_password, request.user)
        if error:
            return error

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            user.set_password(new_password)
            user.token_version += 1
            user.save(update_fields=['password', 'token_version'])
        revoke_all_user_tokens(user)

        response = Response({'detail': '密码已修改，请重新登录'})
        clear_refresh_cookie(response)
        return response


class LogoutAllView(APIView):
    """登出所有设备：自增 token_version 并拉黑全部 refresh，当前会话也一并失效。"""

    permission_classes = (permissions.IsAuthenticated,)
    throttle_classes = [ChangePasswordRateThrottle]

    def post(self, request):
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            user.token_version += 1
            user.save(update_fields=['token_version'])
        revoke_all_user_tokens(user)
        response = Response({'detail': '已登出所有设备，请重新登录'})
        clear_refresh_cookie(response)
        return response


class ChangeEmailView(APIView):
    """登录后换绑邮箱：校验当前密码与新邮箱验证码。"""

    permission_classes = (permissions.IsAuthenticated,)
    throttle_classes = [ChangePasswordRateThrottle]

    def post(self, request):
        email = str(request.data.get('email', '')).strip().lower()
        code = str(request.data.get('email_code', '')).strip()
        password = request.data.get('password') or ''
        if not email or not code:
            return Response({'detail': '请输入新邮箱和验证码'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            django_validate_email(email)
        except DjangoValidationError:
            return Response({'detail': '邮箱格式不正确'}, status=status.HTTP_400_BAD_REQUEST)
        if not request.user.check_password(password):
            return Response({'detail': '当前密码不正确'}, status=status.HTTP_400_BAD_REQUEST)
        if email == (request.user.email or '').lower():
            return Response({'detail': '新邮箱不能与原邮箱相同'}, status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(email__iexact=email).exclude(pk=request.user.pk).exists():
            return Response({'detail': '该邮箱已注册'}, status=status.HTTP_400_BAD_REQUEST)

        ok, message = verify_email_code('change_email', email, code)
        if not ok:
            return Response({'detail': message}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
                return Response({'detail': '该邮箱已注册'}, status=status.HTTP_400_BAD_REQUEST)
            user.email = email
            user.save(update_fields=['email'])
        return Response(UserSerializer(user, context={'request': request}).data)


class PasswordResetRequestView(APIView):
    """找回密码第一步：向已注册邮箱发送验证码。"""

    permission_classes = (permissions.AllowAny,)
    throttle_classes = [PasswordResetRateThrottle]

    def post(self, request):
        email = str(request.data.get('email', '')).strip().lower()
        if not email:
            return Response({'detail': '请输入邮箱'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            django_validate_email(email)
        except DjangoValidationError:
            return Response({'detail': '邮箱格式不正确'}, status=status.HTTP_400_BAD_REQUEST)

        if User.objects.filter(email__iexact=email).exists():
            ok, message = send_verification_code('reset', email)
            if not ok:
                code = status.HTTP_429_TOO_MANY_REQUESTS if '频繁' in message else status.HTTP_500_INTERNAL_SERVER_ERROR
                return Response({'detail': message}, status=code)
        # 无论邮箱是否存在都返回同样的提示
        return Response({'detail': '如果该邮箱已注册，验证码已发送，请查收邮件'})


class PasswordResetConfirmView(APIView):
    """找回密码第二步：校验验证码并设置新密码，旧令牌全部失效。"""

    permission_classes = (permissions.AllowAny,)
    throttle_classes = [PasswordResetRateThrottle]

    def post(self, request):
        email = str(request.data.get('email', '')).strip().lower()
        code = str(request.data.get('code', '')).strip()
        new_password = request.data.get('new_password') or ''
        new_password2 = request.data.get('new_password2') or ''

        if not email or not code:
            return Response({'detail': '请输入邮箱和验证码'}, status=status.HTTP_400_BAD_REQUEST)
        if not new_password:
            return Response({'detail': '请输入新密码'}, status=status.HTTP_400_BAD_REQUEST)
        if new_password != new_password2:
            return Response({'detail': '两次输入的新密码不一致'}, status=status.HTTP_400_BAD_REQUEST)

        user = User.objects.filter(email__iexact=email).first()
        if not user:
            return Response({'detail': '邮箱或验证码不正确'}, status=status.HTTP_400_BAD_REQUEST)

        # 先校验密码强度，避免弱密码白白消耗验证码
        error = _validate_new_password(new_password, user)
        if error:
            return error

        ok, message = verify_email_code('reset', email, code)
        if not ok:
            return Response({'detail': message}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=user.pk)
            user.set_password(new_password)
            user.token_version += 1
            user.save(update_fields=['password', 'token_version'])
        revoke_all_user_tokens(user)

        response = Response({'detail': '密码已重置，请使用新密码登录'})
        clear_refresh_cookie(response)
        return response


class MeView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        serializer = UserSerializer(request.user, context={'request': request})
        return Response(serializer.data)

    def patch(self, request):
        serializer = ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # 行锁 + update_fields：避免并发全字段写覆盖 token_version / password 等安全字段
        old_avatar_name = ''
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            update_fields = []
            if 'avatar' in data:
                old_avatar = user.avatar
                user.avatar = data['avatar']
                update_fields.append('avatar')
                if old_avatar and old_avatar.name != (user.avatar.name if user.avatar else ''):
                    old_avatar_name = old_avatar.name
            if 'display_name' in data:
                user.display_name = data['display_name']
                update_fields.append('display_name')
            if update_fields:
                user.save(update_fields=update_fields)

        # 数据库提交成功后才删除旧头像文件，回滚时不误删
        if old_avatar_name:
            transaction.on_commit(lambda: user.avatar.storage.delete(old_avatar_name))

        user_serializer = UserSerializer(user, context={'request': request})
        return Response(user_serializer.data)


class ProfileView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        user = request.user
        # 统计口径与学习总览、错题本对齐：排除回收站与临时练习卷
        total_notes = Note.objects.filter(
            user=user, notebook__is_deleted=False
        ).count()
        # 正式测验作答次数与平均正确率（按题数加权）均与 LearningOverviewView 一致
        formal_attempts = QuizAttempt.objects.filter(user=user, quiz__is_practice=False)
        total_quizzes = formal_attempts.count()
        totals = formal_attempts.aggregate(answers=Sum('total'), correct=Sum('score'))
        total_answers = totals['answers'] or 0
        avg_rate = (totals['correct'] or 0) / total_answers if total_answers else 0.0
        # 错题数排除所属笔记或笔记本已进回收站的错题，与错题本一致
        total_wrong = WrongQuestion.objects.filter(
            user=user,
            quiz__note__is_deleted=False,
            quiz__note__notebook__is_deleted=False,
        ).values('question').distinct().count()
        blacklisted_ids = BlacklistedToken.objects.values('token_id')
        active_sessions = OutstandingToken.objects.filter(
            user=user, expires_at__gt=timezone.now()
        ).exclude(id__in=blacklisted_ids).count()
        serializer = UserProfileSerializer({
            'id': user.id,
            'username': user.username,
            'display_name': user.display_name,
            'email': user.email,
            'avatar': request.build_absolute_uri(user.avatar.url) if user.avatar else None,
            'date_joined': user.date_joined,
            'last_login': user.last_login,
            'active_sessions': active_sessions,
            'email_verified': bool(user.email),
            'total_notes': total_notes,
            'total_quizzes': total_quizzes,
            'avg_correct_rate': round(avg_rate, 4),
            'total_wrong_questions': total_wrong,
        })

        return Response(serializer.data)
