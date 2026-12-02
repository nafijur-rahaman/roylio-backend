from decimal import Decimal
from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from products.models import Variant
from categories.services import active_category_ids
from .models import Cart, CartItem
from .services import lock_cart,validate_variant
from .serializers import AddItemSerializer,QuantitySerializer,CartOutSerializer
from rest_framework.exceptions import ValidationError
from drf_spectacular.utils import extend_schema

def cart_data(cart):
    items=[]
    total=Decimal('0.00')
    categories=active_category_ids()
    for item in cart.items.select_related('variant__product__brand').order_by('id'):
        v=item.variant
        line=v.effective_price*item.quantity
        try: validate_variant(v,item.quantity,categories); available=True
        except ValidationError: available=False
        total+=line
        items.append({'id':item.pk,'variant_id':v.pk,'product':v.product.name,'sku':v.sku,'attributes':v.attributes,'quantity':item.quantity,'unit_price':str(v.effective_price),'line_total':str(line),'available':available})
    return {'id':cart.pk,'items':items,'subtotal':str(total),'currency':settings.STORE_CURRENCY}
class CartView(APIView):
    @extend_schema(responses=CartOutSerializer)
    def get(self,request):
        cart,_=Cart.objects.get_or_create(user=request.user)
        return Response(cart_data(cart))
    @extend_schema(responses={204:None})
    @transaction.atomic
    def delete(self,request):
        cart=lock_cart(request.user); cart.items.all().delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
class CartItemsView(APIView):
    @extend_schema(request=AddItemSerializer,responses={201:CartOutSerializer,200:CartOutSerializer})
    @transaction.atomic
    def post(self,request):
        serializer=AddItemSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        cart=lock_cart(request.user)
        v=get_object_or_404(Variant.objects.select_related('product__brand'),pk=serializer.validated_data['variant_id'])
        item=cart.items.filter(variant=v).first()
        quantity=serializer.validated_data['quantity']+(item.quantity if item else 0)
        validate_variant(v,quantity)
        if item: item.quantity=quantity; item.save(update_fields=['quantity'])
        else: CartItem.objects.create(cart=cart,variant=v,quantity=quantity)
        return Response(cart_data(cart),status=status.HTTP_201_CREATED if not item else status.HTTP_200_OK)
class CartItemView(APIView):
    @extend_schema(request=QuantitySerializer,responses=CartOutSerializer)
    @transaction.atomic
    def patch(self,request,pk):
        serializer=QuantitySerializer(data=request.data); serializer.is_valid(raise_exception=True)
        cart=lock_cart(request.user)
        item=get_object_or_404(cart.items.select_related('variant__product__brand'),pk=pk)
        quantity=serializer.validated_data['quantity']; validate_variant(item.variant,quantity)
        item.quantity=quantity; item.save(update_fields=['quantity'])
        return Response(cart_data(cart))
    @extend_schema(responses={204:None})
    @transaction.atomic
    def delete(self,request,pk):
        cart=lock_cart(request.user); get_object_or_404(cart.items,pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
