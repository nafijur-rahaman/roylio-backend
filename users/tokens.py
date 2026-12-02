from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from .models import User

VERIFY_SALT = 'roylio.users.email-verification'


def make_email_token(user):
    """Signed, expiring token bound to the user id and current email address."""
    return signing.dumps({'uid': user.pk, 'email': user.email}, salt=VERIFY_SALT)


def user_from_email_token(token):
    """Return the user for a valid, unexpired verification token, else None."""
    try:
        data = signing.loads(token, salt=VERIFY_SALT, max_age=settings.EMAIL_VERIFICATION_MAX_AGE)
        user = User.objects.get(pk=data['uid'], email=data['email'], is_active=True)
    except (signing.BadSignature, User.DoesNotExist, KeyError, TypeError):
        return None
    return user


def make_reset_credentials(user):
    """uid + token from Django's generator: expires (PASSWORD_RESET_TIMEOUT) and dies after the password changes."""
    return urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)


def user_from_reset_credentials(uid, token):
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid)), is_active=True)
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        return None
    return user if default_token_generator.check_token(user, token) else None
