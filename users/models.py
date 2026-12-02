from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.utils import timezone

from utils.validators import validate_bd_phone


class UserManager(BaseUserManager):
    use_in_migrations = True
    def create_user(self, email, password=None, **extra_fields):
        if not email: raise ValueError('Email is required')
        user = self.model(email=self.normalize_email(email).strip().lower(), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user
    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('email_verified', True)
        if not extra_fields['is_staff'] or not extra_fields['is_superuser']:
            raise ValueError('Superuser requires staff and superuser flags')
        return self.create_user(email, password, **extra_fields)

class User(AbstractUser):
    username = None
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=25, blank=True, validators=[validate_bd_phone])
    email_verified = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    password_changed_at = models.DateTimeField(null=True, blank=True)
    # Embedded in every JWT as claim "tv". Bumped whenever the stored password changes, which makes all
    # previously issued access AND refresh tokens invalid at once (exact, unlike timestamp comparison).
    token_version = models.PositiveIntegerField(default=0)
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []
    objects = UserManager()
    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        update_fields = kwargs.get('update_fields')
        if self.pk and not self._state.adding and (update_fields is None or 'password' in update_fields):
            # Any code path that changes the password hash (API, admin, shell, changepassword) revokes sessions.
            stored = type(self).objects.filter(pk=self.pk).values_list('password', flat=True).first()
            if stored is not None and stored != self.password:
                self.token_version += 1
                self.password_changed_at = timezone.now()
                if update_fields is not None:
                    kwargs['update_fields'] = list(update_fields) + ['token_version', 'password_changed_at']
        super().save(*args, **kwargs)

class Address(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='addresses')
    recipient = models.CharField(max_length=120)
    phone = models.CharField(max_length=25, validators=[validate_bd_phone])
    line1 = models.CharField(max_length=255)
    line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    region = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=2, default='BD')
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user'], condition=Q(is_default=True), name='one_default_address_per_user')]
