from django.contrib import admin

from utils.admin import ReadOnlyAdmin
from .models import Brand, Product, Variant, ProductImage, StockMovement


@admin.register(Product)
class ProductAdmin(ReadOnlyAdmin):
    list_display = ('name', 'category', 'brand', 'is_active', 'is_featured')
    search_fields = ('name', 'slug')
    list_filter = ('is_active', 'category')


@admin.register(Variant)
class VariantAdmin(ReadOnlyAdmin):
    list_display = ('sku', 'product', 'price', 'stock', 'is_active')
    search_fields = ('sku', 'product__name')


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyAdmin):
    list_display = ('created_at', 'variant', 'change', 'stock_after', 'reason', 'order_number', 'actor')
    list_filter = ('reason',)
    search_fields = ('variant__sku', 'order_number')


admin.site.register(Brand, ReadOnlyAdmin)
admin.site.register(ProductImage, ReadOnlyAdmin)
