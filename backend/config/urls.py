from django.conf import settings
from django.contrib import admin
from django.urls import path, include, re_path
from django.views.static import serve

from config.observability import health_view, metrics_view

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/auth/', include('users.urls')),
    path('api/v1/', include('notes.urls')),
    path('health/', health_view, name='health'),
    path('metrics/', metrics_view, name='metrics'),
]

# 头像等媒体文件：由 Nginx 的 /media/ 反向代理到 Django 提供（DEBUG=False 时也要可用）
urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]