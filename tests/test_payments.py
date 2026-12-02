from django.db import IntegrityError, transaction
from django.utils import timezone

from audit.models import AuditLog
from payments.models import Payment, PaymentTransaction
from .base import StoreTestCase


class CodCollectionTests(StoreTestCase):
    def setUp(self): self.setup_store(); self.oid = self.place_order()

    def collect(self, user=None):
        return self.api(user or self.staff).post(f'/api/v1/staff/orders/{self.oid}/collect-cod/')

    def deliver(self): self.advance(self.oid, 'confirmed', 'processing', 'shipped', 'delivered')

    def test_collection_requires_delivery(self):
        self.assertEqual(self.collect().status_code, 409)
        self.advance(self.oid, 'confirmed', 'processing', 'shipped'); self.assertEqual(self.collect().status_code, 409)
        self.assertEqual(Payment.objects.get().status, 'unpaid'); self.assertFalse(PaymentTransaction.objects.exists())

    def test_repeated_collection_is_consistent(self):
        self.deliver()
        first = self.collect(); self.assertEqual(first.status_code, 200); paid_at = Payment.objects.get().paid_at
        for _ in range(3): self.assertEqual(self.collect().status_code, 200)
        p = Payment.objects.get(); self.assertEqual((p.status, p.paid_at), ('paid', paid_at))
        tx = PaymentTransaction.objects.get(); self.assertEqual((tx.kind, tx.status, tx.amount, tx.actor), ('cod_collection', 'succeeded', p.amount, self.staff))
        self.assertEqual(AuditLog.objects.filter(action='payments.cod_collected').count(), 1)
        self.assertEqual(sum(e['action'] == 'cod_collected' for e in first.data['events']), 1)

    def test_permissions(self):
        self.deliver()
        self.assertEqual(self.collect(self.make_staff('o@example.com', ['Order Manager'])).status_code, 403)   # orders != money
        self.assertEqual(self.collect(self.customer).status_code, 403)
        self.assertEqual(self.api().post(f'/api/v1/staff/orders/{self.oid}/collect-cod/').status_code, 401)
        self.assertEqual(self.collect(self.make_staff('p@example.com', ['Payment Manager'])).status_code, 200)

    def test_paid_orders_cannot_be_cancelled_and_cancelled_not_collectible(self):
        self.deliver(); self.collect()
        self.assertEqual(self.set_status(self.oid, 'cancelled', reason='x').status_code, 409)
        o2 = self.place_order(key='k2'); self.api(self.customer).post(f'/api/v1/orders/{o2}/cancel/')
        self.assertEqual(self.api(self.staff).post(f'/api/v1/staff/orders/{o2}/collect-cod/').status_code, 409)

    def test_missing_order_is_404(self):
        self.assertEqual(self.api(self.staff).post('/api/v1/staff/orders/99999/collect-cod/').status_code, 404)

    def test_database_constraints(self):
        payment = Payment.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.filter(pk=payment.pk).update(status='paid', paid_at=None)           # paid requires paid_at
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.filter(pk=payment.pk).update(amount=-1)
        mk = lambda **kw: PaymentTransaction.objects.create(payment=payment, kind='cod_collection', status='succeeded', amount=payment.amount, **kw)
        mk()
        with self.assertRaises(IntegrityError), transaction.atomic(): mk()                      # second collection impossible
        PaymentTransaction.objects.create(payment=payment, kind='attempt', status='failed', amount=1, provider='gw', provider_reference='r1')
        with self.assertRaises(IntegrityError), transaction.atomic():                            # provider refs are unique
            PaymentTransaction.objects.create(payment=payment, kind='attempt', status='failed', amount=1, provider='gw', provider_reference='r1')
        Payment.objects.filter(pk=payment.pk).update(status='paid', paid_at=timezone.now())
