"""
URL configuration for roylio_backend.

Routes: /admin/, /health/ (liveness), /health/ready/ (DB + cache readiness), /api/v1/ (API root + app urls),
/api/schema/ and /api/docs/ (Swagger; open in development, admin-session only in production).
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.authentication import SessionAuthentication

from utils import health
from .views import ApiRootView, DocsPermission

api_v1 = [
    path('', ApiRootView.as_view(), name='api-root'),
    path('', include('users.urls')),
    path('', include('categories.urls')),
    path('', include('products.urls')),
    path('', include('cart.urls')),
    path('', include('orders.urls')),
    path('', include('payments.urls')),
]

# Docs: evaluated per request (settings.API_DOCS_PUBLIC): open in development, admin session only otherwise.
_docs = {'authentication_classes': [SessionAuthentication], 'permission_classes': [DocsPermission]}

urlpatterns = [
    path('admin/', admin.site.urls),
    path('health/', health.live),
    path('health/ready/', health.ready),
    path('api/v1/', include(api_v1)),
    path('api/schema/', SpectacularAPIView.as_view(**_docs), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema', **_docs)),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
