from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import generics, viewsets, permissions, status, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError

from utils.tasks import dispatch_on_commit
from .models import User, Address
from .serializers import (RegisterSerializer, LoginSerializer, ProfileSerializer, AddressSerializer, LogoutSerializer,
                          VerifyEmailSerializer, PasswordResetRequestSerializer, PasswordResetConfirmSerializer,
                          PasswordChangeSerializer, DetailSerializer, RefreshSerializer)
from .services import mark_email_verified, set_new_password, revoke_refresh_tokens
from .tasks import send_verification_email, send_password_reset_email
from .tokens import user_from_email_token, user_from_reset_credentials


class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
class RefreshView(TokenRefreshView):
    serializer_class = RefreshSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
class LogoutView(APIView):
    @extend_schema(request=LogoutSerializer, responses={204: None})
    def post(self, request):
        try:
            token = RefreshToken(request.data.get('refresh',''))
            if str(token.get('user_id')) != str(request.user.pk): raise TokenError('Wrong user')
            token.blacklist()
        except (TokenError, AttributeError, TypeError): raise serializers.ValidationError({'refresh':'Invalid refresh token.'})
        return Response(status=status.HTTP_204_NO_CONTENT)
class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = ProfileSerializer
    def get_object(self): return self.request.user


class VerifyEmailView(APIView):
    """Confirm an email address with the token from the verification email."""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
    @extend_schema(request=VerifyEmailSerializer, responses={200: DetailSerializer, 400: DetailSerializer})
    def post(self, request):
        serializer = VerifyEmailSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        user = user_from_email_token(serializer.validated_data['token'])
        if user is None: raise serializers.ValidationError({'token': 'Invalid or expired verification link.'})
        mark_email_verified(user)
        return Response({'detail': 'Email verified.'})


class ResendVerificationView(APIView):
    """Send a fresh verification email to the authenticated user (rate limited)."""
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'verification'
    @extend_schema(request=None, responses={202: DetailSerializer, 200: DetailSerializer})
    def post(self, request):
        if request.user.email_verified: return Response({'detail': 'Email already verified.'})
        dispatch_on_commit(send_verification_email, request.user.pk)
        return Response({'detail': 'Verification email queued.'}, status=status.HTTP_202_ACCEPTED)


class PasswordResetRequestView(APIView):
    """Always answers 202 with the same body, whether or not the email has an account (no enumeration)."""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'password_reset'
    @extend_schema(request=PasswordResetRequestSerializer, responses={202: DetailSerializer})
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email'].strip().lower()
        user = User.objects.filter(email=email, is_active=True).first()
        # Per-address cooldown stops mailbox flooding; applies equally to unknown addresses.
        if cache.add(f'pwreset:{email}', 1, settings.PASSWORD_RESET_COOLDOWN) and user:
            dispatch_on_commit(send_password_reset_email, user.pk)
        return Response({'detail': 'If an account exists for that email, a reset link has been sent.'}, status=status.HTTP_202_ACCEPTED)


class PasswordResetConfirmView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
    @extend_schema(request=PasswordResetConfirmSerializer, responses={200: DetailSerializer, 400: DetailSerializer})
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = user_from_reset_credentials(data['uid'], data['token'])
        if user is None: raise serializers.ValidationError({'token': 'Invalid or expired reset link.'})
        try: validate_password(data['new_password'], user)
        except DjangoValidationError as exc: raise serializers.ValidationError({'new_password': exc.messages})
        with transaction.atomic():
            set_new_password(user, data['new_password'])
            from .services import mark_email_verified as verify
            verify(user)  # the link proved control of the mailbox
        return Response({'detail': 'Password has been reset. Please log in.'})


class PasswordChangeView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
    @extend_schema(request=PasswordChangeSerializer, responses={200: DetailSerializer, 400: DetailSerializer})
    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not request.user.check_password(data['old_password']): raise serializers.ValidationError({'old_password': 'Incorrect password.'})
        try: validate_password(data['new_password'], request.user)
        except DjangoValidationError as exc: raise serializers.ValidationError({'new_password': exc.messages})
        set_new_password(request.user, data['new_password'])
        return Response({'detail': 'Password changed. All sessions were signed out; please log in again.'})


class AddressViewSet(viewsets.ModelViewSet):
    serializer_class = AddressSerializer
    def get_queryset(self): return Address.objects.filter(user=self.request.user).order_by('-is_default','-created_at','-id') if self.request.user.is_authenticated else Address.objects.none()

    @staticmethod
    def _make_default(address):
        Address.objects.filter(user=address.user, is_default=True).exclude(pk=address.pk).update(is_default=False)
        if not address.is_default:
            address.is_default = True
            address.save(update_fields=['is_default'])

    def perform_create(self, serializer):
        with transaction.atomic():
            User.objects.select_for_update().get(pk=self.request.user.pk)  # serialises concurrent creates
            if Address.objects.filter(user=self.request.user).count() >= settings.MAX_ADDRESSES_PER_USER:
                raise serializers.ValidationError({'detail': f'You can save at most {settings.MAX_ADDRESSES_PER_USER} addresses.'})
            make_default = serializer.validated_data.get('is_default') or not Address.objects.filter(user=self.request.user).exists()
            address = serializer.save(user=self.request.user, is_default=False)
            if make_default: self._make_default(address)

    def perform_update(self, serializer):
        with transaction.atomic():
            User.objects.select_for_update().get(pk=self.request.user.pk)
            was_default = serializer.instance.is_default
            wants = serializer.validated_data.get('is_default', was_default)
            if was_default and not wants:
                raise serializers.ValidationError({'is_default': 'Set another address as default instead.'})
            address = serializer.save(is_default=was_default)
            if wants and not was_default: self._make_default(address)

    def perform_destroy(self, instance):
        with transaction.atomic():
            User.objects.select_for_update().get(pk=self.request.user.pk)
            was_default = instance.is_default
            user = instance.user
            instance.delete()
            if was_default:
                nxt = Address.objects.filter(user=user).order_by('-created_at', '-id').first()
                if nxt: self._make_default(nxt)

    @extend_schema(request=None, responses=AddressSerializer)
    @action(detail=True, methods=['post'], url_path='set-default')
    def set_default(self, request, pk=None):
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            address = self.get_object()
            self._make_default(address)
        address.refresh_from_db()
        return Response(self.get_serializer(address).data)
