import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from utils.emails import send_text_email

logger = logging.getLogger(__name__)

RETRY = dict(autoretry_for=(Exception,), retry_backoff=True, retry_backoff_max=600, retry_jitter=True,
             max_retries=5, acks_late=True)


@shared_task(name='orders.send_order_confirmation', **RETRY)
def send_order_confirmation(order_id):
    """Idempotent: the row lock + confirmation_email_sent_at mean retries/redeliveries never double-send
    (a crash between sending and the commit is the only window, and it errs towards one extra email)."""
    from .models import Order
    with transaction.atomic():
        order = Order.objects.select_for_update(of=('self',)).select_related('user', 'payment').prefetch_related('items').get(pk=order_id)
        if order.confirmation_email_sent_at:
            return 'duplicate'
        lines = '\n'.join(f'  {i.quantity} x {i.product_name} ({i.sku}) - {i.line_total} {order.currency}' for i in order.items.all())
        body = (f'Thank you for your order {order.number}.\n\n{lines}\n\nSubtotal: {order.subtotal} {order.currency}\n'
                f'Shipping: {order.shipping_fee} {order.currency}\nTotal: {order.total} {order.currency}\n'
                f'Payment: cash on delivery\n\nDelivery address: {order.address.get("recipient", "")}, '
                f'{order.address.get("line1", "")}, {order.address.get("city", "")}\n')
        send_text_email(order.user.email, f'Order confirmation {order.number}', body)
        order.confirmation_email_sent_at = timezone.now()
        order.save(update_fields=['confirmation_email_sent_at'])
    return 'sent'
