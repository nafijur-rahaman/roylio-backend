"""Real-commit concurrency tests. They need PostgreSQL row locks and fail loudly on any other backend."""
import threading
from decimal import Decimal

from django.db import connections

from orders.models import Order
from payments.models import Payment, PaymentTransaction
from products.models import Variant, StockMovement
from users.models import Address
from .base import PostgresTransactionTestCase


def run_parallel(fns):
    results = [None] * len(fns); barrier = threading.Barrier(len(fns))

    def worker(i, fn):
        try:
            barrier.wait(timeout=10)
            results[i] = fn()
        except Exception as exc:  # surfaced by the assertions
            results[i] = exc
        finally:
            connections.close_all()
    threads = [threading.Thread(target=worker, args=(i, fn)) for i, fn in enumerate(fns)]
    [t.start() for t in threads]; [t.join(timeout=60) for t in threads]
    return results


class ConcurrencyTests(PostgresTransactionTestCase):
    def fill_cart(self, user, qty=1):
        self.api(user).post('/api/v1/cart/items/', {'variant_id': self.variant.pk, 'quantity': qty}, format='json')

    def checkout(self, user, key):
        addr = Address.objects.filter(user=user).first()
        return self.api(user).post('/api/v1/checkout/', {'address_id': addr.pk}, format='json', HTTP_IDEMPOTENCY_KEY=key).status_code

    def test_no_overselling_under_parallel_checkout(self):
        users = [self.make_user(f'u{i}@example.com') for i in range(5)]
        for u in users:
            Address.objects.create(user=u, recipient='R', phone='01712345678', line1='L', city='C', is_default=True); self.fill_cart(u, 1)
        Variant.objects.filter(pk=self.variant.pk).update(stock=2)
        codes = run_parallel([lambda u=u: self.checkout(u, 'k') for u in users])
        self.assertEqual(sorted(codes), [201, 201, 400, 400, 400])
        self.variant.refresh_from_db(); self.assertEqual(self.variant.stock, 0); self.assertEqual(Order.objects.count(), 2)
        self.assertEqual(sum(m.change for m in StockMovement.objects.filter(reason='purchase')), -2)

    def test_same_idempotency_key_creates_one_order(self):
        self.fill_cart(self.customer, 2)
        codes = run_parallel([lambda: self.checkout(self.customer, 'same') for _ in range(6)])
        self.assertEqual(sorted(codes), [200] * 5 + [201])
        self.assertEqual(Order.objects.count(), 1); self.variant.refresh_from_db(); self.assertEqual(self.variant.stock, 8)

    def test_parallel_double_click_with_different_keys_creates_one_order(self):
        self.fill_cart(self.customer, 1)
        codes = run_parallel([lambda i=i: self.checkout(self.customer, f'k{i}') for i in range(4)])
        self.assertEqual(sorted(codes), [201, 400, 400, 400]); self.assertEqual(Order.objects.count(), 1)

    def test_parallel_cancel_restores_stock_once(self):
        oid = self.place_order(qty=3)
        codes = run_parallel([lambda: self.api(self.customer).post(f'/api/v1/orders/{oid}/cancel/').status_code for _ in range(5)])
        self.assertTrue(all(c == 200 for c in codes), codes)
        self.variant.refresh_from_db(); self.assertEqual(self.variant.stock, 10)
        self.assertEqual(StockMovement.objects.filter(reason='cancellation').count(), 1)

    def test_cancel_racing_with_staff_status_change(self):
        oid = self.place_order(qty=2)
        codes = run_parallel([lambda: self.api(self.customer).post(f'/api/v1/orders/{oid}/cancel/').status_code,
                              lambda: self.set_status(oid, 'confirmed').status_code])
        self.assertEqual(Order.objects.get(pk=oid).status in ('cancelled', 'confirmed'), True)
        self.variant.refresh_from_db()
        expected = 10 if Order.objects.get(pk=oid).status == 'cancelled' else 8
        self.assertEqual(self.variant.stock, expected, codes)

    def test_parallel_cod_collection_records_once(self):
        oid = self.place_order(); self.advance(oid, 'confirmed', 'processing', 'shipped', 'delivered')
        codes = run_parallel([lambda: self.api(self.staff).post(f'/api/v1/staff/orders/{oid}/collect-cod/').status_code for _ in range(5)])
        self.assertTrue(all(c == 200 for c in codes), codes)
        self.assertEqual(PaymentTransaction.objects.count(), 1); self.assertEqual(Payment.objects.get().status, 'paid')

    def test_parallel_return_receipt_restocks_once(self):
        oid = self.place_order(qty=4); self.advance(oid, 'confirmed', 'processing', 'shipped', 'failed_delivery')
        codes = run_parallel([lambda: self.api(self.staff).post(f'/api/v1/staff/orders/{oid}/receive-return/', {}, format='json').status_code for _ in range(5)])
        self.assertTrue(all(c == 200 for c in codes), codes)
        self.variant.refresh_from_db(); self.assertEqual(self.variant.stock, 10)
        self.assertEqual(StockMovement.objects.filter(reason='return').count(), 1)

    def test_staff_stock_edit_does_not_clobber_checkout(self):
        self.fill_cart(self.customer, 3)
        codes = run_parallel([lambda: self.checkout(self.customer, 'kk'),
                              lambda: self.api(self.staff).patch(f'/api/v1/staff/variants/{self.variant.pk}/', {'price': '1100.00'}, format='json').status_code])
        self.assertEqual(sorted(codes), [200, 201]); self.variant.refresh_from_db()
        self.assertEqual((self.variant.stock, self.variant.price), (7, Decimal('1100.00')))
        ledger = list(StockMovement.objects.order_by('id').values_list('stock_after', flat=True)); self.assertEqual(ledger, [7])

    def test_adjust_stock_parallel_never_goes_negative(self):
        codes = run_parallel([lambda: self.api(self.staff).post(f'/api/v1/staff/variants/{self.variant.pk}/adjust-stock/', {'delta': -4, 'note': 'x'}, format='json').status_code for _ in range(4)])
        self.assertEqual(sorted(codes), [200, 200, 409, 409]); self.variant.refresh_from_db(); self.assertEqual(self.variant.stock, 2)
