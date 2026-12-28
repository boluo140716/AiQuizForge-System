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

# 关闭限流，避免测试之间互相影响
REST_FRAMEWORK = dict(REST_FRAMEWORK)
REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = {
    'generate_quiz': '1000/min',
}

# 缩短看门狗阈值相关配置，便于测试
QUIZ_STUCK_MINUTES = 10
