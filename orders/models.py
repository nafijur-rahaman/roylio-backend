import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q
from products.models import Variant

def order_number(): return 'ORD-'+uuid.uuid4().hex.upper()
class Order(models.Model):
    class Status(models.TextChoices):
        PENDING='pending','Pending'
        CONFIRMED='confirmed','Confirmed'
        PROCESSING='processing','Processing'
        SHIPPED='shipped','Shipped'
        DELIVERED='delivered','Delivered'
        FAILED_DELIVERY='failed_delivery','Failed delivery'
        RETURNED='returned','Returned'
        CANCELLED='cancelled','Cancelled'
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='orders')
    number=models.CharField(max_length=36,unique=True,default=order_number,editable=False)
    status=models.CharField(max_length=20,choices=Status.choices,default=Status.PENDING,db_index=True)
    address=models.JSONField()
    customer_note=models.CharField(max_length=500,blank=True)
    currency=models.CharField(max_length=3)
    subtotal=models.DecimalField(max_digits=14,decimal_places=2)
    shipping_fee=models.DecimalField(max_digits=14,decimal_places=2)
    total=models.DecimalField(max_digits=14,decimal_places=2)
    idempotency_key=models.CharField(max_length=100)
    checkout_fingerprint=models.CharField(max_length=64)
    # fulfilment
    cancel_reason=models.CharField(max_length=500,blank=True)
    courier_name=models.CharField(max_length=100,blank=True)
    tracking_number=models.CharField(max_length=100,blank=True)
    cancelled_at=models.DateTimeField(null=True,blank=True)
    shipped_at=models.DateTimeField(null=True,blank=True)
    delivered_at=models.DateTimeField(null=True,blank=True)
    returned_at=models.DateTimeField(null=True,blank=True)
    # set once when stock goes back on the shelf; guarantees stock is restored at most once
    stock_restored_at=models.DateTimeField(null=True,blank=True)
    # set once the confirmation email was sent; prevents duplicate notifications on task retries
    confirmation_email_sent_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        ordering=('-created_at','-id')
        permissions=[('receive_return','Can confirm physical receipt of returned goods')]
        indexes=[models.Index(fields=['user','-created_at'],name='order_user_created_idx'),models.Index(fields=['status','-created_at'],name='order_status_created_idx')]
        constraints=[models.UniqueConstraint(fields=['user','idempotency_key'],name='unique_user_checkout_key'),models.CheckConstraint(condition=Q(subtotal__gte=0,shipping_fee__gte=0,total__gte=0),name='order_money_nonnegative')]
class OrderItem(models.Model):
    order=models.ForeignKey(Order,on_delete=models.PROTECT,related_name='items')
    variant=models.ForeignKey(Variant,on_delete=models.PROTECT,related_name='order_items')
    product_name=models.CharField(max_length=200)
    sku=models.CharField(max_length=100)
    attributes=models.JSONField(default=dict)
    unit_price=models.DecimalField(max_digits=12,decimal_places=2)
    quantity=models.PositiveIntegerField()
    line_total=models.DecimalField(max_digits=14,decimal_places=2)
    class Meta:
        constraints=[models.CheckConstraint(condition=Q(quantity__gte=1),name='orderitem_quantity_positive')]
class OrderEvent(models.Model):
    order=models.ForeignKey(Order,on_delete=models.PROTECT,related_name='events')
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True)
    action=models.CharField(max_length=50)
    note=models.CharField(max_length=500,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta: ordering=('created_at','id')
