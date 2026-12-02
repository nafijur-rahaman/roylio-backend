from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken


def revoke_refresh_tokens(user):
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


@transaction.atomic
def set_new_password(user, raw_password):
    """Set the password. User.save() bumps token_version, so every issued access and refresh token stops
    working immediately; outstanding refresh tokens are also blacklisted for hygiene."""
    locked = type(user).objects.select_for_update().get(pk=user.pk)   # serialise concurrent changes
    locked.set_password(raw_password)
    locked.save(update_fields=['password'])
    user.password, user.token_version, user.password_changed_at = locked.password, locked.token_version, locked.password_changed_at
    revoke_refresh_tokens(user)


@transaction.atomic
def mark_email_verified(user):
    if not user.email_verified:
        user.email_verified = True
        user.email_verified_at = timezone.now()
        user.save(update_fields=['email_verified', 'email_verified_at'])
