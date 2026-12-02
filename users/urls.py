from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (RegisterView, LoginView, RefreshView, LogoutView, MeView, AddressViewSet, VerifyEmailView,
                    ResendVerificationView, PasswordResetRequestView, PasswordResetConfirmView, PasswordChangeView)

router = SimpleRouter()
router.register('addresses', AddressViewSet, basename='address')

urlpatterns = [
    path('auth/register/', RegisterView.as_view()),
    path('auth/login/', LoginView.as_view()),
    path('auth/token/refresh/', RefreshView.as_view()),
    path('auth/logout/', LogoutView.as_view()),
    path('auth/me/', MeView.as_view()),
    path('auth/verify-email/', VerifyEmailView.as_view()),
    path('auth/resend-verification/', ResendVerificationView.as_view()),
    path('auth/password-reset/', PasswordResetRequestView.as_view()),
    path('auth/password-reset/confirm/', PasswordResetConfirmView.as_view()),
    path('auth/password-change/', PasswordChangeView.as_view()),
] + router.urls
