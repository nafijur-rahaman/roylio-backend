from django.urls import path

from .views import CollectCODView

urlpatterns = [
    path('staff/orders/<int:pk>/collect-cod/', CollectCODView.as_view(), name='staff-order-collect-cod'),
]
