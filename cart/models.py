from django.conf import settings
from django.db import models
from django.db.models import Q
from products.models import Variant
class Cart(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name='cart')
    updated_at = models.DateTimeField(auto_now=True)
class CartItem(models.Model):
    cart = models.ForeignKey(Cart,on_delete=models.CASCADE,related_name='items')
    variant = models.ForeignKey(Variant,on_delete=models.PROTECT,related_name='cart_items')
    quantity = models.PositiveIntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['cart','variant'],name='one_cart_variant'),models.CheckConstraint(condition=Q(quantity__gte=1,quantity__lte=100),name='cart_quantity_valid')]
