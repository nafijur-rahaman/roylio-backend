from rest_framework.exceptions import ValidationError
from categories.services import active_category_ids
from .models import Cart

def lock_cart(user):
    cart, _ = Cart.objects.get_or_create(user=user)
    return Cart.objects.select_for_update().get(pk=cart.pk)

def validate_variant(variant, quantity, categories=None):
    product = variant.product
    if categories is None: categories = active_category_ids()
    if not variant.is_active or not product.is_active or product.category_id not in categories or (product.brand_id and not product.brand.is_active):
        raise ValidationError({'variant':'Product is no longer available.'})
    if quantity < 1 or quantity > 100: raise ValidationError({'quantity':'Must be between 1 and 100.'})
    if quantity > variant.stock: raise ValidationError({'quantity':f'Only {variant.stock} available for {variant.sku}.'})
