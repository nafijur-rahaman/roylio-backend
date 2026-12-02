from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q, F

from categories.models import Category
from utils.validators import validate_specifications, validate_variant_attributes


class Brand(models.Model):
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    is_active = models.BooleanField(default=True)
    def __str__(self): return self.name

class Product(models.Model):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='products')
    brand = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.PROTECT, related_name='products')
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    short_description = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    specifications = models.JSONField(default=dict, blank=True, validators=[validate_specifications])
    is_active = models.BooleanField(default=False, db_index=True)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        indexes = [models.Index(fields=['category', 'is_active'], name='product_cat_active_idx'),
                   models.Index(fields=['is_active', '-created_at'], name='product_active_new_idx')]
    def __str__(self): return self.name

class Variant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='variants')
    sku = models.CharField(max_length=100, unique=True)
    attributes = models.JSONField(default=dict, blank=True, validators=[validate_variant_attributes])
    price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    sale_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal('0.01'))])
    stock = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=Q(price__gt=0), name='variant_price_positive'), models.CheckConstraint(condition=Q(sale_price__isnull=True)|Q(sale_price__gt=0,sale_price__lte=F('price')), name='variant_sale_valid')]
        indexes = [models.Index(fields=['product', 'is_active'], name='variant_product_active_idx'),
                   models.Index(fields=['is_active', 'stock'], name='variant_active_stock_idx')]
        permissions = [('adjust_stock', 'Can adjust stock manually')]
    @property
    def effective_price(self): return self.sale_price if self.sale_price is not None else self.price
    def __str__(self): return self.sku

class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='products/%Y/%m/')
    alt_text = models.CharField(max_length=200, blank=True)
    position = models.PositiveIntegerField(default=0)
    class Meta:
        ordering = ('position','id')


class StockMovement(models.Model):
    """Append-only inventory ledger. Rows are only written while the variant row is locked."""
    class Reason(models.TextChoices):
        PURCHASE = 'purchase', 'Purchase (order placed)'
        CANCELLATION = 'cancellation', 'Order cancelled'
        RETURN = 'return', 'Return received'
        ADJUSTMENT = 'adjustment', 'Manual adjustment'
    variant = models.ForeignKey(Variant, on_delete=models.PROTECT, related_name='movements')
    change = models.IntegerField()
    stock_after = models.PositiveIntegerField()
    reason = models.CharField(max_length=20, choices=Reason.choices)
    order_number = models.CharField(max_length=36, blank=True, db_index=True)
    note = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ('-created_at', '-id')
        indexes = [models.Index(fields=['variant', '-created_at'], name='stockmove_variant_idx')]
        constraints = [models.CheckConstraint(condition=~Q(change=0), name='stockmove_change_nonzero')]
