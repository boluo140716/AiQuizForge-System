# -*- coding: utf-8 -*-
"""测试专用配置：SQLite 内存库 + 本地内存缓存 + 同步执行 Celery。

用途：在没有 MySQL / Redis / Docker 的机器上跑功能测试，验证业务逻辑，
不改变生产配置。用法：

    python manage.py test notes users --settings=config.test_settings
"""

import tempfile

from .settings import *  # noqa: F401,F403

DEBUG = True

# SQLite 内存库：每条测试独立建表，跑完即弃
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}

# 缓存换成本地内存，避免依赖 Redis
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'test-locmem',
    }
}

# Celery 同步执行，任务立即完成
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# 密码哈希用最快算法，加快测试
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

# 媒体文件写到临时目录
MEDIA_ROOT = tempfile.mkdtemp(prefix='quizforge-test-media-')

# 放宽限流，避免测试之间互相影响（保留全部 scope，勿用新 dict 覆盖）
REST_FRAMEWORK = dict(REST_FRAMEWORK)
_throttle_rates = dict(REST_FRAMEWORK.get('DEFAULT_THROTTLE_RATES', {}))
_throttle_rates.update({
    'generate_quiz': '1000/min',
    'adaptive_quiz': '1000/min',
    'login': '1000/min',
    'register': '1000/min',
    'email_code': '1000/min',
    'password_reset': '1000/min',
    'change_password': '1000/min',
    'token_refresh': '1000/min',
    'stream_ticket': '1000/min',
})
REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = _throttle_rates

# 缩短看门狗阈值相关配置，便于测试
QUIZ_STUCK_MINUTES = 10
