from django.conf import settings
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

ROOT = {
    'auth': ['auth/register/', 'auth/login/', 'auth/token/refresh/', 'auth/logout/', 'auth/me/', 'auth/verify-email/',
             'auth/resend-verification/', 'auth/password-reset/', 'auth/password-reset/confirm/', 'auth/password-change/'],
    'resources': ['addresses/', 'categories/', 'brands/', 'products/', 'cart/', 'checkout/', 'orders/'],
    'staff': ['staff/categories/', 'staff/brands/', 'staff/products/', 'staff/variants/', 'staff/variants/low-stock/',
              'staff/images/', 'staff/stock-movements/', 'staff/orders/'],
}


class ApiRootView(APIView):
    """Index of top-level endpoints (public)."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(responses=inline_serializer('ApiRoot', {'auth': serializers.DictField(), 'resources': serializers.DictField(), 'staff': serializers.DictField()}))
    def get(self, request):
        return Response({group: {p.strip('/'): request.build_absolute_uri(f'/api/v1/{p}') for p in paths} for group, paths in ROOT.items()})


class DocsPermission(permissions.BasePermission):
    """Swagger/schema: public in development; production requires a logged-in staff (admin) session."""
    def has_permission(self, request, view):
        if settings.API_DOCS_PUBLIC:
            return True
        return bool(request.user and request.user.is_authenticated and request.user.is_staff)
