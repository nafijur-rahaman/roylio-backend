from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit.services import record
from orders.models import Order, OrderEvent
from utils.exceptions import Conflict
from .models import Payment, PaymentTransaction


def create_cod_payment(order):
    return Payment.objects.create(order=order, method=Payment.Method.COD, amount=order.total, currency=order.currency)


def lock_cancellable_payment(order):
    """Lock the payment row of an order; paid orders need a refund workflow instead of cancellation."""
    payment = Payment.objects.select_for_update().get(order=order)
    if payment.status == Payment.Status.PAID: raise Conflict('Paid orders require a refund workflow.')
    return payment


def cancel_payment(payment):
    payment.status = Payment.Status.CANCELLED
    payment.save(update_fields=['status'])


@transaction.atomic
def mark_cod_collected(order_id, actor, request=None):
    """Idempotent: the order and payment rows are locked, and a unique constraint allows only one
    COD collection transaction per payment, so repeated/concurrent calls cannot double-record."""
    order = get_object_or_404(Order.objects.select_for_update(), pk=order_id)
    payment = Payment.objects.select_for_update().get(order=order)
    if order.status != Order.Status.DELIVERED or payment.method != Payment.Method.COD:
        raise Conflict('COD collection requires a delivered COD order.')
    if payment.status == Payment.Status.PAID: return order
    if payment.status != Payment.Status.UNPAID: raise Conflict('Payment is not collectible.')
    now = timezone.now()
    payment.status = Payment.Status.PAID; payment.paid_at = now
    payment.save(update_fields=['status', 'paid_at'])
    PaymentTransaction.objects.create(payment=payment, kind=PaymentTransaction.Kind.COD_COLLECTION,
                                      status=PaymentTransaction.Status.SUCCEEDED, amount=payment.amount, actor=actor)
    OrderEvent.objects.create(order=order, actor=actor, action='cod_collected')
    record(request, 'payments.cod_collected', payment, actor=actor, order=order.number, amount=str(payment.amount))
    return order
