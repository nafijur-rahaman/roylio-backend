"""One customer's whole journey over real HTTP + real JWTs (no force_authenticate for the customer)."""
from decimal import Decimal

from django.core import mail
from django.core.cache import cache
from rest_framework.test import APIClient

from categories.models import Category
from products.models import Brand, Product, Variant
from .base import StoreTestCase, link_param

PW = 'Completely-New-987!'


class CustomerJourneyTests(StoreTestCase):
    def setUp(self):
        cache.clear()
        self.staff = self.make_staff()
        root = Category.objects.create(name='Fashion', slug='fashion')
        sub = Category.objects.create(name='Shirts', slug='shirts', parent=root)
        brand = Brand.objects.create(name='Acme', slug='acme')
        self.shirt = Product.objects.create(name='Cotton Shirt', slug='cotton-shirt', category=sub, brand=brand, is_active=True)
        self.v1 = Variant.objects.create(product=self.shirt, sku='SH-M', attributes={'size': 'M'}, price=Decimal('1200'), sale_price=Decimal('1000'), stock=5)
        self.v2 = Variant.objects.create(product=self.shirt, sku='SH-L', attributes={'size': 'L'}, price=Decimal('1200'), stock=0)

    def test_register_to_invoice(self):
        web = APIClient()
        # 1. register -> verification email queued after commit
        with self.captureOnCommitCallbacks(execute=True):
            r = web.post('/api/v1/auth/register/', {'email': 'Buyer@Example.com', 'password': PW, 'first_name': 'B', 'phone': '+8801712345678'}, format='json')
        self.assertEqual(r.status_code, 201); self.assertNotIn('password', r.data)
        self.assertEqual(len(mail.outbox), 1); self.assertEqual(mail.outbox[0].to, ['buyer@example.com'])
        # 2. login works before verification; shopping works; ordering is blocked until verified
        tokens = web.post('/api/v1/auth/login/', {'email': 'BUYER@example.com', 'password': PW}, format='json').data
        web.credentials(HTTP_AUTHORIZATION='Bearer ' + tokens['access'])
        me = web.get('/api/v1/auth/me/').data; self.assertEqual((me['email'], me['email_verified'], me['phone'], me['is_staff']), ('buyer@example.com', False, '01712345678', False))
        addr = web.post('/api/v1/addresses/', {'recipient': 'Buyer', 'phone': '01712345678', 'line1': 'House 1', 'city': 'Dhaka'}, format='json')
        self.assertEqual(addr.status_code, 201); self.assertTrue(addr.data['is_default'])
        self.assertEqual(web.post('/api/v1/cart/items/', {'variant_id': self.v1.pk, 'quantity': 2}, format='json').status_code, 201)
        r = web.post('/api/v1/checkout/', {}, format='json', HTTP_IDEMPOTENCY_KEY='try-1')
        self.assertEqual((r.status_code, r.data['detail'].code), (403, 'email_not_verified'))
        # 3. verify email via the emailed link, then the same session can order
        token = link_param(mail.outbox[0].body, 'token')
        self.assertEqual(APIClient().post('/api/v1/auth/verify-email/', {'token': token}, format='json').status_code, 200)
        self.assertTrue(web.get('/api/v1/auth/me/').data['email_verified'])
        # 4. browse the public catalog (anonymous)
        anon = APIClient()
        self.assertEqual([c['slug'] for c in anon.get('/api/v1/categories/').data['results']], ['fashion', 'shirts'])
        listing = anon.get('/api/v1/products/?category=fashion&brand=acme&search=cotton&ordering=min_price').data['results']
        self.assertEqual([p['slug'] for p in listing], ['cotton-shirt']); self.assertEqual(listing[0]['min_price'], '1000.00')
        detail = anon.get('/api/v1/products/cotton-shirt/').data
        self.assertEqual({v['sku']: v['in_stock'] for v in detail['variants']}, {'SH-M': True, 'SH-L': False})
        self.assertNotIn('stock', detail['variants'][0])                                  # exact stock is not public
        self.assertEqual(anon.get('/api/v1/products/?max_price=500').data['count'], 0)
        # 5. cart rules: out-of-stock and over-stock rejected, totals correct
        self.assertEqual(web.post('/api/v1/cart/items/', {'variant_id': self.v2.pk}, format='json').status_code, 400)
        self.assertEqual(web.post('/api/v1/cart/items/', {'variant_id': self.v1.pk, 'quantity': 9}, format='json').status_code, 400)
        cart = web.get('/api/v1/cart/').data; self.assertEqual((cart['subtotal'], cart['items'][0]['quantity'], cart['items'][0]['available']), ('2000.00', 2, True))
        # 6. COD checkout (default address), idempotent replay, confirmation email once
        with self.captureOnCommitCallbacks(execute=True):
            r = web.post('/api/v1/checkout/', {'customer_note': 'Call first'}, format='json', HTTP_IDEMPOTENCY_KEY='real-1')
        self.assertEqual(r.status_code, 201, r.data); order = r.data
        self.assertEqual((order['status'], order['total'], order['payment']['method'], order['payment']['status'], order['address']['line1']), ('pending', '2080.00', 'cod', 'unpaid', 'House 1'))
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(web.post('/api/v1/checkout/', {'customer_note': 'Call first'}, format='json', HTTP_IDEMPOTENCY_KEY='real-1').status_code, 200)
        self.assertEqual(len(mail.outbox), 2); self.assertIn(order['number'], mail.outbox[1].subject)         # 1 verification + 1 confirmation
        self.assertEqual(web.get('/api/v1/cart/').data['items'], []); self.v1.refresh_from_db(); self.assertEqual(self.v1.stock, 3)
        # 7. order tracking as staff ships it with a courier
        staff = self.api(self.staff); oid = order['id']
        for s in ('confirmed', 'processing'): self.assertEqual(staff.post(f'/api/v1/staff/orders/{oid}/status/', {'status': s}, format='json').status_code, 200)
        self.assertEqual(staff.post(f'/api/v1/staff/orders/{oid}/status/', {'status': 'shipped', 'courier_name': 'Steadfast', 'tracking_number': 'SF-1001'}, format='json').status_code, 200)
        mine = web.get(f'/api/v1/orders/{oid}/').data
        self.assertEqual((mine['status'], mine['courier_name'], mine['tracking_number']), ('shipped', 'Steadfast', 'SF-1001'))
        self.assertEqual([e['action'] for e in mine['events']], ['placed', 'confirmed', 'processing', 'shipped'])
        self.assertEqual(web.get('/api/v1/orders/?status=shipped').data['count'], 1); self.assertEqual(web.get('/api/v1/orders/?status=pending').data['count'], 0)
        self.assertEqual(web.post(f'/api/v1/orders/{oid}/cancel/').status_code, 409)       # too late for the customer to cancel
        # 8. delivery + cash collected, invoice reflects it
        staff.post(f'/api/v1/staff/orders/{oid}/status/', {'status': 'delivered'}, format='json')
        self.assertEqual(staff.post(f'/api/v1/staff/orders/{oid}/collect-cod/').status_code, 200)
        inv = web.get(f'/api/v1/orders/{oid}/invoice/'); html = inv.content.decode()
        self.assertEqual(inv.status_code, 200)
        for needle in (order['number'], 'Cotton Shirt', 'SH-M', '2080.00', 'House 1', 'Steadfast', 'SF-1001', 'Paid'): self.assertIn(needle, html)
        # 9. isolation: another customer sees nothing of it
        other = self.make_user('someone@example.com'); oc = self.api(other)
        self.assertEqual(oc.get('/api/v1/orders/').data['count'], 0)
        self.assertEqual(oc.get(f'/api/v1/orders/{oid}/').status_code, 404); self.assertEqual(oc.get(f'/api/v1/orders/{oid}/invoice/').status_code, 404)
        # 10. logout kills the refresh token
        self.assertEqual(web.post('/api/v1/auth/logout/', {'refresh': tokens['refresh']}, format='json').status_code, 204)
        self.assertEqual(APIClient().post('/api/v1/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json').status_code, 401)
