from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import CheckoutView, OrderViewSet, StaffOrderViewSet

router = SimpleRouter()
router.register('orders', OrderViewSet, basename='order')
router.register('staff/orders', StaffOrderViewSet, basename='staff-order')

urlpatterns = [path('checkout/', CheckoutView.as_view())] + router.urls
