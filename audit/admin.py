from django.contrib import admin

from utils.admin import ReadOnlyAdmin
from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ('created_at', 'actor_email', 'action', 'target_type', 'target_id', 'ip_address')
    list_filter = ('action',)
    search_fields = ('actor_email', 'target_id', 'action')
