from rest_framework.permissions import BasePermission, DjangoModelPermissions


class IsStoreStaff(BasePermission):
    """Authenticated staff account. Specific rights are enforced by the permission classes below."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_staff)


class StaffModelPermissions(DjangoModelPermissions):
    """Django model permissions (add/change/delete/view) for staff CRUD viewsets, including GET."""
    perms_map = {
        'GET': ['%(app_label)s.view_%(model_name)s'], 'OPTIONS': [], 'HEAD': ['%(app_label)s.view_%(model_name)s'],
        'POST': ['%(app_label)s.add_%(model_name)s'], 'PUT': ['%(app_label)s.change_%(model_name)s'],
        'PATCH': ['%(app_label)s.change_%(model_name)s'], 'DELETE': ['%(app_label)s.delete_%(model_name)s'],
    }


def has_perm(codename):
    """Permission class factory: staff user holding the given 'app_label.codename' permission."""
    class _HasPerm(BasePermission):
        def has_permission(self, request, view):
            u = request.user
            return bool(u and u.is_authenticated and u.is_staff and u.has_perm(codename))
    _HasPerm.__name__ = f'HasPerm[{codename}]'
    return _HasPerm


class StaffActionPermission(BasePermission):
    """Per-action permission map. Views declare `staff_perms = {'list': 'orders.view_order', '*': ...}`.
    Actions without an entry (and no '*') are denied."""
    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_staff):
            return False
        perms = getattr(view, 'staff_perms', {})
        key = getattr(view, 'action', None) or request.method.lower()
        perm = perms.get(key, perms.get('*'))
        return bool(perm) and user.has_perm(perm)
