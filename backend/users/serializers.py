from django.utils import timezone
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .models import User
from .security import verify_email_code
from django.contrib.auth.password_validation import validate_password


class VersionedTokenObtainPairSerializer(TokenObtainPairSerializer):
    """把用户令牌版本写入 JWT，改密/重置密码后旧令牌自动失效。"""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['tv'] = user.token_version
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        # SimpleJWT 默认 UPDATE_LAST_LOGIN=False，显式记录最近登录时间
        User.objects.filter(pk=self.user.pk).update(last_login=timezone.now())
        return data


class RegisterSerializer(serializers.ModelSerializer):  # 自定义注册序列化器
    password = serializers.CharField(write_only=True, required=True, validators=[validate_password])
    password2 = serializers.CharField(write_only=True, required=True)
    email = serializers.EmailField(required=True)
    email_code = serializers.CharField(write_only=True, required=True, max_length=6)

    class Meta:
        model = User
        fields = ('username', 'email', 'email_code', 'password', 'password2')

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError('该邮箱已注册')
        return email

    def validate(self, attrs):
        if attrs['password'] != attrs['password2']:
            raise serializers.ValidationError({"password": "两次密码不一致"})
        ok, message = verify_email_code('register', attrs.get('email', ''), attrs.get('email_code', ''))
        if not ok:
            raise serializers.ValidationError({"email_code": message})
        return attrs

    def create(self, validated_data):  # 重写create方法，创建用户时自动设置密码
        validated_data.pop('password2')  # 移除password2字段
        validated_data.pop('email_code')
        user = User.objects.create_user(**validated_data)
        return user

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'avatar', 'display_name')

class ProfileUpdateSerializer(serializers.Serializer):
    avatar = serializers.ImageField(required=False, allow_null=True)
    display_name = serializers.CharField(max_length=50, required=False, allow_blank=True)

    def validate_display_name(self, value):
        return value.strip()

    def validate_avatar(self, value):
        if value is None:
            return None
        if value.size > 2 * 1024 * 1024:
            raise serializers.ValidationError('头像文件不能超过 2MB')
        ext = value.name.split('.')[-1].lower()
        if ext not in ('jpg', 'jpeg', 'png'):
            raise serializers.ValidationError('仅支持 JPG/PNG 格式')
        try:
            value.seek(0)
            with Image.open(value) as img:
                img.verify()
                fmt = (img.format or '').upper()
                width, height = img.size
        except (UnidentifiedImageError, OSError, ValueError):
            raise serializers.ValidationError('头像文件不是有效的图片')
        expected_fmt = 'JPEG' if ext in ('jpg', 'jpeg') else 'PNG'
        if fmt != expected_fmt:
            raise serializers.ValidationError('图片内容与文件扩展名不一致')
        if width > 4096 or height > 4096 or width * height > 16_000_000:
            raise serializers.ValidationError('头像尺寸不能超过 4096×4096')
        value.seek(0)
        return value

class UserProfileSerializer(serializers.Serializer):
    id=serializers.IntegerField(read_only=True)
    username=serializers.CharField(read_only=True)
    display_name=serializers.CharField(read_only=True, allow_blank=True)
    email=serializers.EmailField(read_only=True)
    avatar=serializers.CharField(read_only=True, allow_null=True)
    date_joined=serializers.DateTimeField(read_only=True)
    last_login=serializers.DateTimeField(read_only=True, allow_null=True)
    active_sessions=serializers.IntegerField(read_only=True)
    email_verified=serializers.BooleanField(read_only=True)

    #学习统计
    #总笔记数
    total_notes=serializers.IntegerField(read_only=True)
    #总测验数
    total_quizzes=serializers.IntegerField(read_only=True)
    #总错题数
    total_wrong_questions=serializers.IntegerField(read_only=True)
    #平均正确率
    avg_correct_rate=serializers.FloatField(read_only=True)
