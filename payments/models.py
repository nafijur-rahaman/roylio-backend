from django.conf import settings
from django.db import models
from django.db.models import Q


class Payment(models.Model):
    """The current payment state of an order (one per order). Individual money events are recorded as
    PaymentTransaction rows so online providers can add attempts, refunds and webhooks later."""
    class Status(models.TextChoices):
        UNPAID='unpaid','Unpaid'
        PENDING='pending','Pending'
        PAID='paid','Paid'
        FAILED='failed','Failed'
        REFUNDED='refunded','Refunded'
        CANCELLED='cancelled','Cancelled'
    class Method(models.TextChoices):
        COD='cod','Cash on delivery'
    order=models.OneToOneField('orders.Order',on_delete=models.PROTECT,related_name='payment')
    method=models.CharField(max_length=30,choices=Method.choices,default=Method.COD)
    status=models.CharField(max_length=20,choices=Status.choices,default=Status.UNPAID)
    amount=models.DecimalField(max_digits=14,decimal_places=2)
    currency=models.CharField(max_length=3)
    provider=models.CharField(max_length=30,blank=True,help_text='Gateway name for online methods; empty for COD.')
    provider_reference=models.CharField(max_length=200,blank=True)
    paid_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        permissions=[('collect_cod','Can record cash-on-delivery collection')]
        constraints=[
            models.CheckConstraint(condition=Q(amount__gte=0),name='payment_amount_nonnegative'),
            models.CheckConstraint(condition=~Q(status='paid')|Q(paid_at__isnull=False),name='payment_paid_has_paid_at'),
            models.UniqueConstraint(fields=['provider','provider_reference'],condition=~Q(provider_reference=''),name='payment_provider_ref_unique'),
        ]
        indexes=[models.Index(fields=['status'],name='payment_status_idx')]


class PaymentTransaction(models.Model):
    """Append-only money event. COD collection is a transaction of kind 'cod_collection'; at most one per payment."""
    class Kind(models.TextChoices):
        COD_COLLECTION='cod_collection','COD collection'
        ATTEMPT='attempt','Online payment attempt'
        REFUND='refund','Refund'
    class Status(models.TextChoices):
        SUCCEEDED='succeeded','Succeeded'
        FAILED='failed','Failed'
        PENDING='pending','Pending'
    payment=models.ForeignKey(Payment,on_delete=models.PROTECT,related_name='transactions')
    kind=models.CharField(max_length=20,choices=Kind.choices)
    status=models.CharField(max_length=20,choices=Status.choices)
    amount=models.DecimalField(max_digits=14,decimal_places=2)
    provider=models.CharField(max_length=30,blank=True)
    provider_reference=models.CharField(max_length=200,blank=True)
    metadata=models.JSONField(default=dict,blank=True)
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL,related_name='+')
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=('-created_at','-id')
        constraints=[
            models.UniqueConstraint(fields=['payment'],condition=Q(kind='cod_collection'),name='one_cod_collection_per_payment'),
            models.UniqueConstraint(fields=['provider','provider_reference'],condition=~Q(provider_reference=''),name='paytx_provider_ref_unique'),
            models.CheckConstraint(condition=Q(amount__gte=0),name='paytx_amount_nonnegative'),
        ]
