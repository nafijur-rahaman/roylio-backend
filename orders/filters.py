from django.db.models import Q
from django_filters import rest_framework as filters

from payments.models import Payment
from .models import Order


class OrderFilter(filters.FilterSet):
    """Customer order history filters. `status` may repeat: ?status=pending&status=shipped"""
    status = filters.MultipleChoiceFilter(choices=Order.Status.choices)
    payment_status = filters.ChoiceFilter(field_name='payment__status', choices=Payment.Status.choices)
    created_after = filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    created_before = filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    min_total = filters.NumberFilter(field_name='total', lookup_expr='gte')
    max_total = filters.NumberFilter(field_name='total', lookup_expr='lte')
    q = filters.CharFilter(method='filter_q', help_text='Order number or product name contains')

    def filter_q(self, qs, name, value):
        return qs.filter(Q(number__icontains=value) | Q(items__product_name__icontains=value)).distinct()

    class Meta:
        model = Order
        fields = []


class StaffOrderFilter(OrderFilter):
    # existing staff contract: ?payment__status=
    payment__status = filters.ChoiceFilter(field_name='payment__status', choices=Payment.Status.choices)
    tracking_number = filters.CharFilter(lookup_expr='iexact')
    user = filters.NumberFilter(field_name='user_id')

    def filter_q(self, qs, name, value):
        return qs.filter(Q(number__icontains=value) | Q(user__email__icontains=value) | Q(items__product_name__icontains=value)).distinct()
