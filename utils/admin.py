from django.contrib import admin


class ReadOnlyAdmin(admin.ModelAdmin):
    """Admin that only lists/inspects rows; writes go through the staff API and service rules."""
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
