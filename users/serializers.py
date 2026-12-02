from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from utils.validators import normalize_bd_phone
from .models import User, Address


def _normalize_phone(value):
    if not value: return value
    try: return normalize_bd_phone(value)
    except DjangoValidationError as exc: raise serializers.ValidationError(exc.messages)


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)
    class Meta:
        model = User
        fields = ('id','email','password','first_name','last_name','phone')
        read_only_fields = ('id',)
    def validate_phone(self, value): return _normalize_phone(value)
    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email=value).exists(): raise serializers.ValidationError('Email already registered.')
        return value
    def validate(self, attrs):
        candidate = User(email=attrs['email'], first_name=attrs.get('first_name',''), last_name=attrs.get('last_name',''))
        try: validate_password(attrs['password'], candidate)
        except DjangoValidationError as exc: raise serializers.ValidationError({'password':exc.messages})
        return attrs
    def create(self, validated_data):
        from django.db import IntegrityError, transaction
        from utils.tasks import dispatch_on_commit
        from .tasks import send_verification_email
        try:
            with transaction.atomic():
                user = User.objects.create_user(**validated_data)
                dispatch_on_commit(send_verification_email, user.pk)
                return user
        except IntegrityError: raise serializers.ValidationError({'email':'Email already registered.'})

class LoginSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['tv'] = user.token_version   # copied into the access token too
        return token
    def validate(self, attrs):
        attrs['email'] = attrs['email'].strip().lower()
        return super().validate(attrs)

class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id','email','first_name','last_name','phone','is_staff','email_verified')
        read_only_fields = ('id','email','is_staff','email_verified')
    def validate_phone(self, value): return _normalize_phone(value)

class AddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        exclude = ('user',)
        read_only_fields = ('id','created_at')
    def validate_phone(self, value): return _normalize_phone(value)
    def validate_country(self, value):
        if len(value)!=2 or not value.isascii() or not value.isalpha(): raise serializers.ValidationError('Use a two-letter country code.')
        return value.upper()


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()

class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=500)

class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()

class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=50)
    token = serializers.CharField(max_length=200)
    new_password = serializers.CharField(trim_whitespace=False, max_length=128)

class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(trim_whitespace=False, max_length=128)
    new_password = serializers.CharField(trim_whitespace=False, max_length=128)

class DetailSerializer(serializers.Serializer):
    detail = serializers.CharField()


class RefreshSerializer(TokenRefreshSerializer):
    """Refuses refresh tokens minted before a password change/reset, or for deactivated users."""
    def validate(self, attrs):
        try:
            refresh = RefreshToken(attrs['refresh'])        # signature, expiry and blacklist checks
        except TokenError as exc:
            raise InvalidToken(exc.args[0])
        user = User.objects.filter(pk=refresh.get('user_id')).first()
        if user is None or not user.is_active or int(refresh.get('tv', 0)) != user.token_version:
            raise InvalidToken('Token is no longer valid; please log in again.')
        return super().validate(attrs)
