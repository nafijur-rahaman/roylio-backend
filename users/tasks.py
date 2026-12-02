import logging

from celery import shared_task

from utils.emails import frontend_url, send_text_email
from .models import User
from .tokens import make_email_token, make_reset_credentials

logger = logging.getLogger(__name__)

RETRY = dict(autoretry_for=(Exception,), retry_backoff=True, retry_backoff_max=600, retry_jitter=True,
             max_retries=5, acks_late=True)


@shared_task(name='users.send_verification_email', **RETRY)
def send_verification_email(user_id):
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None or user.email_verified:
        return 'skipped'
    link = frontend_url('verify-email', token=make_email_token(user))
    send_text_email(user.email, 'Verify your email address',
                    f'Welcome!\n\nConfirm your email address by opening this link (valid for 24 hours):\n{link}\n\n'
                    'If you did not create an account, ignore this email.')
    return 'sent'


@shared_task(name='users.send_password_reset_email', **RETRY)
def send_password_reset_email(user_id):
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return 'skipped'
    uid, token = make_reset_credentials(user)
    link = frontend_url('reset-password', uid=uid, token=token)
    send_text_email(user.email, 'Reset your password',
                    f'Use this link to choose a new password (valid for 1 hour, single use):\n{link}\n\n'
                    'If you did not request this, you can ignore this email; your password is unchanged.')
    return 'sent'
