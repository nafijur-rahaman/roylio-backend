from urllib.parse import urlencode

from django.conf import settings
from django.core.mail import send_mail


def frontend_url(path, **params):
    return f"{settings.FRONTEND_URL.rstrip('/')}/{path.lstrip('/')}?{urlencode(params)}"


def send_text_email(to, subject, body):
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to], fail_silently=False)
