from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from orders.models import Order
from orders.tasks import send_order_confirmation


class Command(BaseCommand):
    help = ('Recovery sweep for order confirmation emails that were never sent (broker/SMTP outage). '
            'Run from cron/systemd timer every few minutes. Safe to repeat: the task itself is idempotent.')

    def add_arguments(self, parser):
        parser.add_argument('--older-than-minutes', type=int, default=10, help='Give the normal path time to finish first.')
        parser.add_argument('--max-age-hours', type=int, default=72, help='Never mail about orders older than this.')
        parser.add_argument('--limit', type=int, default=200)
        parser.add_argument('--inline', action='store_true', help='Send in this process instead of queueing (use when the broker is down).')

    def handle(self, *args, **opts):
        now = timezone.now()
        orders = (Order.objects.filter(confirmation_email_sent_at__isnull=True,
                                       created_at__lte=now - timedelta(minutes=opts['older_than_minutes']),
                                       created_at__gte=now - timedelta(hours=opts['max_age_hours']))
                  .exclude(status=Order.Status.CANCELLED).order_by('id').values_list('pk', flat=True)[:opts['limit']])
        sent = failed = 0
        for pk in list(orders):
            try:
                send_order_confirmation.run(pk) if opts['inline'] else send_order_confirmation.delay(pk)
                sent += 1
            except Exception as exc:
                failed += 1
                self.stderr.write(f'order {pk}: {exc}')
        self.stdout.write(f"{sent} confirmation(s) {'sent' if opts['inline'] else 'queued'}, {failed} failed.")
