from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _sync_groups(sender, **kwargs):
    from .groups import sync_staff_groups
    sync_staff_groups()


class UsersConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'users'

    def ready(self):
        # Keep the staff groups in step with the schema after every migrate (idempotent).
        from . import schema  # noqa: F401  (registers the Swagger auth scheme)
        post_migrate.connect(_sync_groups, sender=self, dispatch_uid='users.sync_staff_groups')
