from rest_framework import serializers
class AddItemSerializer(serializers.Serializer):
    variant_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1,max_value=100,default=1)
class QuantitySerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1,max_value=100)
class CartItemOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    variant_id = serializers.IntegerField()
    product = serializers.CharField()
    sku = serializers.CharField()
    attributes = serializers.JSONField()
    quantity = serializers.IntegerField()
    unit_price = serializers.CharField()
    line_total = serializers.CharField()
    available = serializers.BooleanField()
class CartOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    items = CartItemOutSerializer(many=True)
    subtotal = serializers.CharField()
    currency = serializers.CharField()
