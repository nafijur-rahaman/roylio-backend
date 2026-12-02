from unittest import mock

from django.core import mail
from django.utils import timezone

from audit.models import AuditLog
from orders.models import Order
from orders.tasks import send_order_confirmation
from payments.models import Payment
from products.models import StockMovement, Variant
from .base import StoreTestCase


class LedgerAndCancellationTests(StoreTestCase):
    def setUp(self): self.setup_store(stock=10)
    def stock(self): return Variant.objects.get(pk=self.variant.pk).stock

    def test_purchase_and_cancellation_are_ledgered_once(self):
        oid = self.place_order(qty=3); self.assertEqual(self.stock(), 7)
        m = StockMovement.objects.get(reason='purchase'); self.assertEqual((m.change, m.stock_after, m.actor), (-3, 7, self.customer))
        self.assertEqual(m.order_number, Order.objects.get(pk=oid).number)
        c = self.api(self.customer)
        r = c.post(f'/api/v1/orders/{oid}/cancel/', {'reason': 'Changed my mind'}, format='json'); self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['cancel_reason'], 'Changed my mind')
        self.assertEqual(c.post(f'/api/v1/orders/{oid}/cancel/').status_code, 200)       # repeat is a no-op
        self.assertEqual(self.stock(), 10)
        self.assertEqual(StockMovement.objects.filter(reason='cancellation').count(), 1)
        self.assertIsNotNone(Order.objects.get(pk=oid).stock_restored_at)

    def test_staff_cancel_needs_reason_and_restocks_before_shipping_only(self):
        oid = self.place_order(qty=2)
        self.assertEqual(self.set_status(oid, 'cancelled').status_code, 400)
        self.advance(oid, 'confirmed', 'processing')
        r = self.set_status(oid, 'cancelled', reason='Out of courier coverage'); self.assertEqual(r.status_code, 200)
        self.assertEqual(self.stock(), 10); self.assertEqual(Payment.objects.get().status, 'cancelled')
        self.assertTrue(AuditLog.objects.filter(action='orders.status_changed', target_id=str(oid)).exists())
        oid2 = self.place_order(qty=1, key='k2'); self.advance(oid2, 'confirmed', 'processing', 'shipped')
        self.assertEqual(self.set_status(oid2, 'cancelled', reason='late').status_code, 409)   # shipped goods cannot be "cancelled"

    def test_invalid_transitions_and_customer_limits(self):
        oid = self.place_order()
        for target in ('delivered', 'shipped', 'processing', 'failed_delivery', 'returned'):
            self.assertEqual(self.set_status(oid, target).status_code, 409, target)
        self.advance(oid, 'confirmed')
        self.assertEqual(self.api(self.customer).post(f'/api/v1/orders/{oid}/cancel/').status_code, 409)   # only while pending
        self.advance(oid, 'processing', 'shipped', 'delivered')
        for target in ('cancelled', 'shipped', 'confirmed', 'failed_delivery'):
            self.assertEqual(self.set_status(oid, target, reason='x').status_code, 409, target)
        self.assertEqual(self.api(self.other).post(f'/api/v1/orders/{oid}/cancel/').status_code, 404)

    def test_shipping_details(self):
        oid = self.place_order(); url = f'/api/v1/staff/orders/{oid}/shipping/'
        self.assertEqual(self.api(self.staff).post(url, {'courier_name': 'Pathao'}, format='json').status_code, 409)
        self.advance(oid, 'confirmed', 'processing')
        r = self.set_status(oid, 'shipped', courier_name='Steadfast', tracking_number='SF123'); self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data['courier_name'], r.data['tracking_number']), ('Steadfast', 'SF123')); self.assertIsNotNone(r.data['shipped_at'])
        r = self.api(self.staff).post(url, {'courier_name': 'Pathao', 'tracking_number': 'P9'}, format='json')
        self.assertEqual(r.data['tracking_number'], 'P9'); self.assertEqual(self.api(self.staff).post(url, {}, format='json').status_code, 400)
        self.assertEqual(self.api(self.customer).get(f'/api/v1/orders/{oid}/').data['tracking_number'], 'P9')


class ReturnTests(StoreTestCase):
    def setUp(self): self.setup_store(stock=10)
    def stock(self): return Variant.objects.get(pk=self.variant.pk).stock
    def receive(self, oid, **kw): return self.api(self.staff).post(f'/api/v1/staff/orders/{oid}/receive-return/', kw, format='json')

    def test_failed_delivery_does_not_restock_until_return_confirmed(self):
        oid = self.place_order(qty=2); self.advance(oid, 'confirmed', 'processing', 'shipped', 'failed_delivery')
        self.assertEqual(self.stock(), 8)                                                  # still not sellable
        self.assertFalse(StockMovement.objects.filter(reason='return').exists())
        r = self.receive(oid, note='Box received'); self.assertEqual(r.status_code, 200); self.assertEqual(r.data['status'], 'returned')
        self.assertEqual(self.stock(), 10); self.assertEqual(Payment.objects.get().status, 'cancelled')
        self.assertEqual(self.receive(oid).status_code, 200)                              # repeat: no double restock
        self.assertEqual(self.stock(), 10); self.assertEqual(StockMovement.objects.filter(reason='return').count(), 1)
        self.assertTrue(AuditLog.objects.filter(action='orders.return_received').exists())
        self.assertEqual(self.set_status(oid, 'shipped').status_code, 409)               # terminal

    def test_failed_delivery_can_be_reshipped(self):
        oid = self.place_order(); self.advance(oid, 'confirmed', 'processing', 'shipped', 'failed_delivery', 'shipped', 'delivered')
        self.assertEqual(self.stock(), 9)

    def test_return_without_restock_for_damaged_goods(self):
        oid = self.place_order(qty=2); self.advance(oid, 'confirmed', 'processing', 'shipped', 'failed_delivery')
        self.assertEqual(self.receive(oid, restock=False).status_code, 200)
        self.assertEqual(self.stock(), 8); self.assertIsNone(Order.objects.get(pk=oid).stock_restored_at)

    def test_return_after_delivery_with_collected_cod_flags_refund(self):
        oid = self.place_order(); self.advance(oid, 'confirmed', 'processing', 'shipped', 'delivered')
        self.api(self.staff).post(f'/api/v1/staff/orders/{oid}/collect-cod/')
        r = self.receive(oid); self.assertEqual(r.status_code, 200)
        self.assertEqual(Payment.objects.get().status, 'paid')                            # no refund is faked
        self.assertIn('refund', r.data['events'][-1]['note']); self.assertEqual(self.stock(), 10)

    def test_return_requires_right_state_and_permission(self):
        oid = self.place_order(); self.assertEqual(self.receive(oid).status_code, 409)
        self.advance(oid, 'confirmed', 'processing', 'shipped', 'failed_delivery')
        pay_mgr = self.api(self.make_staff('p@example.com', ['Payment Manager']))
        self.assertEqual(pay_mgr.post(f'/api/v1/staff/orders/{oid}/receive-return/', {}, format='json').status_code, 403)
        self.assertEqual(self.api(self.customer).post(f'/api/v1/staff/orders/{oid}/receive-return/').status_code, 403)


class HistoryAndInvoiceTests(StoreTestCase):
    def setUp(self): self.setup_store(stock=50)

    def test_history_filters_and_isolation(self):
        a = self.place_order(key='a'); b = self.place_order(qty=3, key='b'); self.place_order(user=self.other, key='o')
        self.advance(b, 'confirmed'); c = self.api(self.customer)
        ids = lambda q: {o['id'] for o in c.get('/api/v1/orders/' + q).data['results']}
        self.assertEqual(ids(''), {a, b})
        self.assertEqual(ids('?status=confirmed'), {b}); self.assertEqual(ids('?status=confirmed&status=pending'), {a, b})
        self.assertEqual(ids('?min_total=2000'), {b}); self.assertEqual(ids('?max_total=2000'), {a})
        self.assertEqual(ids('?q=t-shirt'), {a, b}); self.assertEqual(ids('?q=' + Order.objects.get(pk=a).number), {a})
        today = timezone.localdate().isoformat()
        self.assertEqual(ids(f'?created_after={today}&created_before={today}'), {a, b}); self.assertEqual(ids('?created_before=2000-01-01'), set())
        self.assertEqual(ids('?payment_status=unpaid'), {a, b}); self.assertEqual(c.get('/api/v1/orders/?status=bogus').status_code, 400)
        self.assertEqual([o['id'] for o in c.get('/api/v1/orders/?ordering=total').data['results']], [a, b])

    def test_invoice_access_and_escaping(self):
        oid = self.place_order(); self.address.recipient = '<script>alert(1)</script>'; self.address.save()
        oid2 = self.place_order(key='k2')
        r = self.api(self.customer).get(f'/api/v1/orders/{oid2}/invoice/')
        self.assertEqual(r.status_code, 200); self.assertIn('text/html', r['Content-Type'])
        body = r.content.decode(); self.assertIn(Order.objects.get(pk=oid2).number, body); self.assertIn('&lt;script&gt;', body); self.assertNotIn('<script>', body)
        self.assertIn("default-src 'none'", r['Content-Security-Policy'])
        self.assertEqual(self.api(self.other).get(f'/api/v1/orders/{oid}/invoice/').status_code, 404)
        self.assertEqual(self.api().get(f'/api/v1/orders/{oid}/invoice/').status_code, 401)
        self.assertEqual(self.api(self.staff).get(f'/api/v1/staff/orders/{oid}/invoice/').status_code, 200)
        self.assertEqual(self.api(self.customer).get(f'/api/v1/staff/orders/{oid}/invoice/').status_code, 403)


class ConfirmationEmailTests(StoreTestCase):
    def setUp(self): self.setup_store(stock=10)

    def checkout(self, key='k', exec_=True):
        c = self.api(self.customer); c.post('/api/v1/cart/items/', {'variant_id': self.variant.pk, 'quantity': 1}, format='json')
        with self.captureOnCommitCallbacks(execute=exec_) as cbs:
            r = c.post('/api/v1/checkout/', {'address_id': self.address.pk}, format='json', HTTP_IDEMPOTENCY_KEY=key)
        return r, cbs

    def test_email_sent_once_after_commit(self):
        r, cbs = self.checkout(); self.assertEqual(r.status_code, 201); self.assertEqual(len(cbs), 1)
        self.assertEqual(len(mail.outbox), 1); self.assertIn(r.data['number'], mail.outbox[0].subject); self.assertEqual(mail.outbox[0].to, [self.customer.email])
        order = Order.objects.get(pk=r.data['id']); self.assertIsNotNone(order.confirmation_email_sent_at)
        self.assertEqual(send_order_confirmation(order.pk), 'duplicate'); self.assertEqual(len(mail.outbox), 1)   # redelivery is a no-op
        with self.captureOnCommitCallbacks(execute=True):                                                          # idempotent replay
            self.api(self.customer).post('/api/v1/checkout/', {'address_id': self.address.pk}, format='json', HTTP_IDEMPOTENCY_KEY='k')
        self.assertEqual(len(mail.outbox), 1)

    def test_nothing_dispatched_until_commit_and_not_on_failure(self):
        r, cbs = self.checkout(exec_=False); self.assertEqual(len(mail.outbox), 0); self.assertEqual(len(cbs), 1)
        c = self.api(self.customer); c.post('/api/v1/cart/items/', {'variant_id': self.variant.pk, 'quantity': 5}, format='json')
        Variant.objects.filter(pk=self.variant.pk).update(stock=1)
        with self.captureOnCommitCallbacks(execute=True) as cbs:
            self.assertEqual(c.post('/api/v1/checkout/', {'address_id': self.address.pk}, format='json', HTTP_IDEMPOTENCY_KEY='k2').status_code, 400)
        self.assertEqual(cbs, [])

    def test_failed_send_is_not_marked_sent_and_can_retry(self):
        r, _ = self.checkout(exec_=False); oid = r.data['id']
        with mock.patch('orders.tasks.send_text_email', side_effect=OSError('smtp down')):
            with self.assertRaises(OSError): send_order_confirmation.run(oid)
        self.assertIsNone(Order.objects.get(pk=oid).confirmation_email_sent_at)
        self.assertEqual(send_order_confirmation.run(oid), 'sent'); self.assertEqual(len(mail.outbox), 1)

    def test_broker_outage_does_not_break_checkout(self):
        with mock.patch.object(send_order_confirmation, 'delay', side_effect=ConnectionError('redis down')):
            r, _ = self.checkout()
        self.assertEqual(r.status_code, 201); self.assertEqual(Order.objects.count(), 1)

    def test_retry_policy(self):
        for task in (send_order_confirmation,):
            self.assertEqual(task.max_retries, 5); self.assertTrue(task.retry_backoff); self.assertTrue(task.acks_late)
        from users.tasks import send_verification_email, send_password_reset_email
        for task in (send_verification_email, send_password_reset_email): self.assertEqual(task.max_retries, 5)
