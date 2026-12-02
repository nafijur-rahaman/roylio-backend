from rest_framework import serializers
from payments.serializers import PaymentSerializer
from .models import Order,OrderItem,OrderEvent
class CheckoutSerializer(serializers.Serializer):
    address_id=serializers.IntegerField(min_value=1,required=False,help_text='Omit to use your default address.')
    customer_note=serializers.CharField(max_length=500,allow_blank=True,required=False,default='')
    payment_method=serializers.ChoiceField(choices=['cod'],default='cod')
class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model=OrderItem
        fields=('id','variant','product_name','sku','attributes','unit_price','quantity','line_total')
class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model=OrderEvent
        fields=('action','note','created_at')
class OrderSerializer(serializers.ModelSerializer):
    items=OrderItemSerializer(many=True,read_only=True)
    payment=PaymentSerializer(read_only=True)
    events=EventSerializer(many=True,read_only=True)
    class Meta:
        model=Order
        fields=('id','number','status','address','customer_note','currency','subtotal','shipping_fee','total','items','payment','events',
                'cancel_reason','courier_name','tracking_number','shipped_at','delivered_at','returned_at','created_at','updated_at')
class StaffOrderSerializer(OrderSerializer):
    class Meta(OrderSerializer.Meta): fields=OrderSerializer.Meta.fields+('user',)
class StatusSerializer(serializers.Serializer):
    status=serializers.ChoiceField(choices=Order.Status.choices)
    reason=serializers.CharField(max_length=500,required=False,allow_blank=True,default='',help_text='Required when cancelling.')
    courier_name=serializers.CharField(max_length=100,required=False,allow_blank=True,default='')
    tracking_number=serializers.CharField(max_length=100,required=False,allow_blank=True,default='')
    def validate(self, attrs):
        if attrs['status']=='cancelled' and not attrs['reason'].strip(): raise serializers.ValidationError({'reason':'A cancellation reason is required.'})
        return attrs
class CancelSerializer(serializers.Serializer):
    reason=serializers.CharField(max_length=500,required=False,allow_blank=True,default='')
class ShippingSerializer(serializers.Serializer):
    courier_name=serializers.CharField(max_length=100)
    tracking_number=serializers.CharField(max_length=100,required=False,allow_blank=True,default='')
class ReceiveReturnSerializer(serializers.Serializer):
    restock=serializers.BooleanField(default=True,help_text='Put the returned items back on sale. Use false for damaged goods.')
    note=serializers.CharField(max_length=300,required=False,allow_blank=True,default='')
