import hashlib
import json
from decimal import Decimal
from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied

from audit.services import record
from users.models import Address
from categories.services import active_category_ids
from cart.services import lock_cart,validate_variant
from payments.services import create_cod_payment,lock_cancellable_payment,cancel_payment
from payments.models import Payment
from products.inventory import change_stock, lock_variants
from products.models import StockMovement
from utils.exceptions import Conflict
from utils.tasks import dispatch_on_commit
from .models import Order,OrderItem,OrderEvent
from .tasks import send_order_confirmation

def order_queryset(): return Order.objects.select_related('payment').prefetch_related('items','events')

@transaction.atomic
def checkout(user, data, key):
    if not key or len(key)>100: raise ValidationError({'idempotency_key':'Supply an Idempotency-Key header (1–100 characters).'})
    fingerprint=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    cart=lock_cart(user)
    existing=Order.objects.filter(user=user,idempotency_key=key).first()
    if existing:
        if existing.checkout_fingerprint!=fingerprint: raise Conflict('Idempotency key already used for a different request.')
        return existing,False
    if settings.REQUIRE_VERIFIED_EMAIL_FOR_CHECKOUT and not user.email_verified:
        raise PermissionDenied('Verify your email address before placing an order.', code='email_not_verified')
    if data.get('address_id'):
        address=get_object_or_404(Address,user=user,pk=data['address_id'])
    else:
        address=Address.objects.filter(user=user,is_default=True).first()
        if address is None: raise ValidationError({'address_id':'Provide address_id or set a default address.'})
    items=list(cart.items.order_by('variant_id'))
    if not items: raise ValidationError({'cart':'Cart is empty.'})
    if len(items)>100: raise ValidationError({'cart':'Maximum 100 distinct items per order.'})
    # Lock variant rows in pk order (consistent order avoids deadlocks); of=('self',) avoids nullable joined brand rows.
    variants=lock_variants([i.variant_id for i in items])
    categories=active_category_ids()
    subtotal=Decimal('0.00'); lines=[]
    for item in items:
        v=variants[item.variant_id]; validate_variant(v,item.quantity,categories)
        price=v.effective_price; line=price*item.quantity; subtotal+=line
        lines.append(OrderItem(variant=v,product_name=v.product.name,sku=v.sku,attributes=v.attributes,unit_price=price,quantity=item.quantity,line_total=line))
    shipping=settings.STORE_SHIPPING_FEE; total=subtotal+shipping
    if total>Decimal('999999999999.99'): raise ValidationError({'cart':'Order total exceeds maximum.'})
    snapshot={k:getattr(address,k) for k in ('recipient','phone','line1','line2','city','region','postal_code','country')}
    order=Order.objects.create(user=user,address=snapshot,customer_note=data['customer_note'],currency=settings.STORE_CURRENCY,subtotal=subtotal,shipping_fee=shipping,total=total,idempotency_key=key,checkout_fingerprint=fingerprint)
    for line in lines:
        line.order=order
        try: change_stock(variants[line.variant_id],-line.quantity,StockMovement.Reason.PURCHASE,actor=user,order_number=order.number)
        except Conflict: raise Conflict('Stock changed. Please review your cart.')
    OrderItem.objects.bulk_create(lines)
    create_cod_payment(order)
    OrderEvent.objects.create(order=order,actor=user,action='placed')
    cart.items.all().delete()
    dispatch_on_commit(send_order_confirmation,order.pk)
    return order,True

# 'returned' is deliberately absent: it is only reachable through receive_return (physical confirmation).
TRANSITIONS={'pending':{'confirmed','cancelled'},'confirmed':{'processing','cancelled'},'processing':{'shipped','cancelled'},
             'shipped':{'delivered','failed_delivery'},'failed_delivery':{'shipped'},'delivered':set(),'returned':set(),'cancelled':set()}

def _restock(order, reason, actor):
    """Put the order's items back on the shelf exactly once (guarded by stock_restored_at). Caller holds the order lock."""
    if order.stock_restored_at: return False
    lines=list(order.items.order_by('variant_id'))
    variants=lock_variants([i.variant_id for i in lines])
    for item in lines: change_stock(variants[item.variant_id],item.quantity,reason,actor=actor,order_number=order.number)
    order.stock_restored_at=timezone.now()
    return True

@transaction.atomic
def transition_order(order_id,actor,target,staff=False,reason='',courier_name='',tracking_number='',request=None):
    qs=Order.objects.select_for_update()
    if not staff: qs=qs.filter(user=actor)
    order=get_object_or_404(qs,pk=order_id)
    if not staff and (target!='cancelled' or order.status!='pending'):
        if target=='cancelled' and order.status=='cancelled': return order
        raise Conflict('Customers can only cancel pending orders.')
    if order.status==target: return order
    if target==Order.Status.RETURNED: raise Conflict('Use the receive-return action to confirm a physical return.')
    if target not in TRANSITIONS[order.status]: raise Conflict(f'Cannot move from {order.status} to {target}.')
    previous=order.status; now=timezone.now()
    fields=['status','updated_at']
    if target=='cancelled':
        payment=lock_cancellable_payment(order)
        _restock(order,StockMovement.Reason.CANCELLATION,actor)
        cancel_payment(payment)
        order.cancel_reason=(reason or '')[:500]; order.cancelled_at=now
        fields+=['cancel_reason','cancelled_at','stock_restored_at']
    elif target=='shipped':
        order.shipped_at=order.shipped_at or now; fields.append('shipped_at')
        if courier_name: order.courier_name=courier_name; fields.append('courier_name')
        if tracking_number: order.tracking_number=tracking_number; fields.append('tracking_number')
    elif target=='delivered':
        order.delivered_at=now; fields.append('delivered_at')
    order.status=target; order.save(update_fields=fields)
    OrderEvent.objects.create(order=order,actor=actor,action=target,note=(reason or '')[:500])
    if staff: record(request,'orders.status_changed',order,actor=actor,order=order.number,**{'from':previous,'to':target,'reason':reason or ''})
    return order

@transaction.atomic
def receive_return(order_id,actor,restock=True,note='',request=None):
    """Staff confirms the goods physically came back. Only now may stock return to sale (and only once).
    restock=False records the return without restocking (e.g. damaged goods; adjust stock manually later)."""
    order=get_object_or_404(Order.objects.select_for_update(),pk=order_id)
    if order.status==Order.Status.RETURNED: return order
    if order.status not in (Order.Status.FAILED_DELIVERY,Order.Status.DELIVERED):
        raise Conflict('Only failed-delivery or delivered orders can be marked returned.')
    payment=Payment.objects.select_for_update().get(order=order)
    refund_note=''
    if payment.status==Payment.Status.UNPAID: cancel_payment(payment)
    elif payment.status==Payment.Status.PAID: refund_note=' Payment was collected: refund must be handled manually.'
    restocked=_restock(order,StockMovement.Reason.RETURN,actor) if restock else False
    order.status=Order.Status.RETURNED; order.returned_at=timezone.now()
    order.save(update_fields=['status','returned_at','stock_restored_at','updated_at'])
    OrderEvent.objects.create(order=order,actor=actor,action='returned',note=((note or '')+refund_note)[:500])
    record(request,'orders.return_received',order,actor=actor,order=order.number,restocked=restocked,note=note or '')
    return order

@transaction.atomic
def update_shipping(order_id,actor,courier_name,tracking_number,request=None):
    order=get_object_or_404(Order.objects.select_for_update(),pk=order_id)
    if order.status not in (Order.Status.PROCESSING,Order.Status.SHIPPED,Order.Status.FAILED_DELIVERY):
        raise Conflict('Courier details can only be set while processing, shipped or failed delivery.')
    order.courier_name=courier_name; order.tracking_number=tracking_number
    order.save(update_fields=['courier_name','tracking_number','updated_at'])
    OrderEvent.objects.create(order=order,actor=actor,action='shipping_updated',note=f'{courier_name} {tracking_number}'.strip()[:500])
    record(request,'orders.shipping_updated',order,actor=actor,order=order.number,courier=courier_name,tracking=tracking_number)
    return order
