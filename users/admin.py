from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group
from rest_framework_simplejwt.token_blacklist.admin import BlacklistedTokenAdmin, OutstandingTokenAdmin
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from audit.services import record
from utils.admin import ReadOnlyAdmin
from .models import User, Address
from .services import revoke_refresh_tokens

PRIVILEGE_FIELDS = ('is_staff', 'is_superuser', 'groups', 'user_permissions', 'email_verified')


class SuperuserOnlyMixin:
    """Security-critical admin sections (permission definitions, token tables) are superuser-only, so a staff
    member holding e.g. auth.change_group cannot grant themselves new rights and bypass the granular groups."""
    def has_module_permission(self, request): return request.user.is_active and request.user.is_superuser
    def has_view_permission(self, request, obj=None): return self.has_module_permission(request)
    def has_add_permission(self, request): return self.has_module_permission(request)
    def has_change_permission(self, request, obj=None): return self.has_module_permission(request)
    def has_delete_permission(self, request, obj=None): return self.has_module_permission(request)


class SecureGroupAdmin(SuperuserOnlyMixin, GroupAdmin):
    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        record(request, 'group.updated', form.instance, permissions=sorted(p.codename for p in form.instance.permissions.all()))


class SecureOutstandingTokenAdmin(SuperuserOnlyMixin, OutstandingTokenAdmin): pass
class SecureBlacklistedTokenAdmin(SuperuserOnlyMixin, BlacklistedTokenAdmin): pass


for model, old_admin in ((Group, SecureGroupAdmin), (OutstandingToken, SecureOutstandingTokenAdmin), (BlacklistedToken, SecureBlacklistedTokenAdmin)):
    if admin.site.is_registered(model):
        admin.site.unregister(model)
    admin.site.register(model, old_admin)


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    ordering = ('email',)
    list_display = ('email','first_name','last_name','is_staff','is_active','email_verified')
    list_filter = ('is_staff','is_active','email_verified','groups')
    search_fields = ('email','first_name','last_name')
    readonly_fields = ('last_login','date_joined','email_verified_at','password_changed_at','token_version')
    fieldsets = ((None,{'fields':('email','password')}),('Personal',{'fields':('first_name','last_name','phone')}),('Verification',{'fields':('email_verified','email_verified_at','password_changed_at','token_version')}),('Permissions',{'fields':('is_active','is_staff','is_superuser','groups','user_permissions')}),('Dates',{'fields':('last_login','date_joined')}))
    add_fieldsets = ((None,{'classes':('wide',),'fields':('email','password1','password2')}),)

    # --- privilege-escalation guards: only superusers manage privileges or touch superuser accounts ---
    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if not request.user.is_superuser:
            fields += list(PRIVILEGE_FIELDS)
        return fields

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser else qs.filter(is_superuser=False)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_delete_permission(request, obj)

    # --- every change is audited; password changes revoke sessions (User.save bumps token_version) ---
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change:
            fields = sorted(f for f in form.changed_data if f != 'password')
            record(request, 'user.admin_update', obj, fields=fields, password_changed='password' in form.changed_data)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if change and {'groups', 'user_permissions', 'is_staff', 'is_superuser'} & set(form.changed_data):
            record(request, 'user.permissions_changed', form.instance,
                   groups=sorted(g.name for g in form.instance.groups.all()), is_staff=form.instance.is_staff,
                   is_superuser=form.instance.is_superuser)

    def user_change_password(self, request, id, form_url=''):
        response = super().user_change_password(request, id, form_url)
        user = User.objects.filter(pk=id).first()
        if request.method == 'POST' and user and response.status_code == 302:
            revoke_refresh_tokens(user)
            record(request, 'user.admin_password_changed', user)
        return response

    def delete_model(self, request, obj):
        record(request, 'user.deleted', obj, email=obj.email)
        super().delete_model(request, obj)


admin.site.register(Address, ReadOnlyAdmin)
