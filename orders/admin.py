from django.contrib import admin

from utils.admin import ReadOnlyAdmin
from .models import Order, OrderItem, OrderEvent


@admin.register(Order)
class OrderAdmin(ReadOnlyAdmin):
    list_display = ('number', 'user', 'status', 'total', 'tracking_number', 'created_at')
    list_filter = ('status',)
    search_fields = ('number', 'user__email', 'tracking_number')


admin.site.register(OrderItem, ReadOnlyAdmin)
admin.site.register(OrderEvent, ReadOnlyAdmin)
