from django.urls import path
from .views import (
    RegisterView,
    MeView,
    ProfileView,
    LoginView,
    LogoutView,
    CookieTokenRefreshView,
    ChangePasswordView,
    ChangeEmailView,
    LogoutAllView,
    PasswordResetRequestView,
    PasswordResetConfirmView,
    SendEmailCodeView,
)

urlpatterns = [
    path('register/', RegisterView.as_view(), name='register'),
    path('email-code/', SendEmailCodeView.as_view(), name='email-code'),
    path('login/', LoginView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', CookieTokenRefreshView.as_view(), name='token_refresh'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('change-password/', ChangePasswordView.as_view(), name='change-password'),
    path('change-email/', ChangeEmailView.as_view(), name='change-email'),
    path('logout-all/', LogoutAllView.as_view(), name='logout-all'),
    path('password-reset/request/', PasswordResetRequestView.as_view(), name='password-reset-request'),
    path('password-reset/confirm/', PasswordResetConfirmView.as_view(), name='password-reset-confirm'),
    path('me/', MeView.as_view(), name='me'),
    path('profile/', ProfileView.as_view(), name='profile'),
]
