import os
from pathlib import Path
from datetime import timedelta
from decouple import config


# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config('SECRET_KEY')  # 必须由环境变量或 .env 提供，不设默认值

DEBUG = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config(
    'ALLOWED_HOSTS',
    default='localhost,127.0.0.1',
    cast=lambda v: [h.strip() for h in v.split(',') if h.strip()],
)

# ===== 应用注册 =====
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # 第三方
    'corsheaders',
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'django_filters',
    # 本地应用
    'users',
    'notes',
]

# ===== 中间件 =====
MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',      
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# ===== 数据库配置（MySQL）=====
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': config('DB_NAME', default='quizforge_db'),
        'USER': config('DB_USER', default='root'),
        'PASSWORD': config('DB_PASSWORD'),  # 必须由环境变量或 .env 提供
        'HOST': config('DB_HOST', default='127.0.0.1'),
        'PORT': config('DB_PORT', default='3306'),
    }
}

# ===== Redis 配置 =====
REDIS_HOST = config('REDIS_HOST', default='127.0.0.1')
REDIS_PORT = config('REDIS_PORT', default='6379')

REDIS_PASSWORD = config('REDIS_PASSWORD', default='')

CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': f'redis://:{REDIS_PASSWORD}@{REDIS_HOST}:{REDIS_PORT}/1',
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
        }
    }
}

# ===== 用户模型 =====
AUTH_USER_MODEL = 'users.User'

# ===== 密码验证 =====
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ===== 国际化 =====
LANGUAGE_CODE = 'zh-hans'
TIME_ZONE = 'Asia/Shanghai'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'

# 媒体文件配置（用户上传头像等）
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ===== REST Framework 配置 =====
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'users.authentication.VersionedJWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
    'DEFAULT_FILTER_BACKENDS':[
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',    
    ],
    'DEFAULT_THROTTLE_CLASSES': [],
    'DEFAULT_THROTTLE_RATES': {
        'generate_quiz': '5/min',  # 每分钟最多生成5个测验
        'adaptive_quiz': '10/min',  # 自适应练习组卷单独限流
        'login': '10/min',
        'register': '5/min',
        'email_code': '10/min',
        'password_reset': '10/min',
        'change_password': '10/min',
        'token_refresh': '120/min',
        'stream_ticket': '120/min',
    },
}

# ===== JWT 配置 =====
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,       # 每次刷新轮换 refresh
    'BLACKLIST_AFTER_ROTATION': True,    # 旧 refresh 立即拉黑
    'AUTH_HEADER_TYPES': ('Bearer',),
}

# ===== 认证 Cookie / 邮箱验证配置 =====
AUTH_REFRESH_COOKIE = 'qf_refresh'
AUTH_REFRESH_COOKIE_PATH = '/api/v1/auth/'
# 部署在 HTTPS 时请通过环境变量设为 true
AUTH_COOKIE_SECURE = config('AUTH_COOKIE_SECURE', default=False, cast=bool)

EMAIL_BACKEND = config(
    'EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend'
)
EMAIL_HOST = config('EMAIL_HOST', default='')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)  # 465 端口 SSL（如 163/QQ 邮箱）时设为 true，同时 EMAIL_USE_TLS=false
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='QuizForge <no-reply@quizforge.local>')

# ===== CORS 跨域配置（前端经 Nginx 同源代理，一般只在本地开发直连时需要）=====
CORS_ALLOWED_ORIGINS = config(
    'CORS_ALLOWED_ORIGINS',
    default='http://localhost:3000,http://127.0.0.1:3000',
    cast=lambda v: [o.strip() for o in v.split(',') if o.strip()],
)
CORS_ALLOW_CREDENTIALS = True



#异步任务配置
CELERY_BROKER_URL = f'redis://:{config("REDIS_PASSWORD", default="")}@{config("REDIS_HOST", default="127.0.0.1")}:{config("REDIS_PORT", default="6379")}/0'
CELERY_RESULT_BACKEND = f'redis://:{config("REDIS_PASSWORD", default="")}@{config("REDIS_HOST", default="127.0.0.1")}:{config("REDIS_PORT", default="6379")}/0'
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'Asia/Shanghai'

# ===== Celery 可靠性配置 =====
CELERY_TASK_ACKS_LATE = True                    # 任务执行完才确认；worker 崩溃时任务可重投
CELERY_TASK_REJECT_ON_WORKER_LOST = True        # worker 掉线，任务退回队列
CELERY_TASK_ACKS_ON_FAILURE_OR_TIMEOUT = False  # 失败/超时不提前确认（交给重试与看门狗）
CELERY_WORKER_PREFETCH_MULTIPLIER = 1           # 一次只取一个任务，避免任务囤积在单个 worker
CELERY_TASK_TIME_LIMIT = 300                    # 单任务硬超时 5 分钟
CELERY_TASK_SOFT_TIME_LIMIT = 240               # 单任务软超时 4 分钟（可捕获做清理）

# 看门狗：超过该分钟数仍无心跳更新的 processing 任务，视为卡死并回收
QUIZ_STUCK_MINUTES = 10

# Celery Beat 定时任务：每 2 分钟跑一次看门狗
CELERY_BEAT_SCHEDULE = {
    'reap-stuck-quizzes': {
        'task': 'notes.task.reap_stuck_quizzes',
        'schedule': 120.0,
    },
}

# ===== AI 服务配置 =====
AI_SERVICE_URL = config('AI_SERVICE_URL', default='http://127.0.0.1:8001')
AI_SERVICE_TOKEN = config('AI_SERVICE_TOKEN')  # 必须由环境变量或 .env 提供，不设默认值