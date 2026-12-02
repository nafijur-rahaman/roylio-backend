import re
from decimal import Decimal
from io import BytesIO
from urllib.parse import unquote

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, TransactionTestCase
from PIL import Image
from rest_framework.test import APIClient

from categories.models import Category
from products.models import Product, Variant
from users.models import User, Address

PASSWORD = 'Strong-Password-789!'


def png(name='photo.png', size=(200, 200)):
    buf = BytesIO()
    Image.new('RGB', size, 'red').save(buf, 'PNG')
    return SimpleUploadedFile(name, buf.getvalue(), 'image/png')


def link_param(body, name):
    return unquote(re.search(rf'{name}=([^\s&]+)', body).group(1))


class StoreMixin:
    """Shared fixtures: verified customers, staff with chosen groups, one active product/variant."""
    def make_user(self, email, verified=True, **kw):
        return User.objects.create_user(email, PASSWORD, email_verified=verified, **kw)

    def make_staff(self, email='staff@example.com', groups=None):
        user = self.make_user(email, is_staff=True)
        names = groups if groups is not None else list(Group.objects.values_list('name', flat=True))
        user.groups.set(Group.objects.filter(name__in=names))
        return user

    def api(self, user=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        return client

    def setup_store(self, stock=10):
        self.customer = self.make_user('customer@example.com')
        self.other = self.make_user('other@example.com')
        self.staff = self.make_staff()
        self.address = Address.objects.create(user=self.customer, recipient='Customer', phone='01712345678',
                                              line1='Road 1', city='Dhaka', is_default=True)
        self.category = Category.objects.create(name='Clothing', slug='clothing')
        self.product = Product.objects.create(name='T-Shirt', slug='t-shirt', category=self.category, is_active=True)
        self.variant = Variant.objects.create(product=self.product, sku='TEE-M', price=Decimal('1000.00'), stock=stock)

    def place_order(self, user=None, qty=1, key='key-1', variant=None, address=None):
        user = user or self.customer
        client = self.api(user)
        variant = variant or self.variant
        r = client.post('/api/v1/cart/items/', {'variant_id': variant.pk, 'quantity': qty}, format='json')
        assert r.status_code in (200, 201), r.data
        address = address or Address.objects.filter(user=user).first()
        if address is None:
            address = Address.objects.create(user=user, recipient='R', phone='01712345678', line1='L', city='C', is_default=True)
        r = client.post('/api/v1/checkout/', {'address_id': address.pk}, format='json', HTTP_IDEMPOTENCY_KEY=key)
        assert r.status_code == 201, r.data
        return r.data['id']

    def set_status(self, order_id, status, user=None, **extra):
        return self.api(user or self.staff).post(f'/api/v1/staff/orders/{order_id}/status/', {'status': status, **extra}, format='json')

    def advance(self, order_id, *states):
        for s in states:
            r = self.set_status(order_id, s)
            assert r.status_code == 200, (s, r.data)


class StoreTestCase(StoreMixin, TestCase):
    pass


class PostgresTransactionTestCase(StoreMixin, TransactionTestCase):
    """Real commits + threads. Requires PostgreSQL (row locks); never silently runs on SQLite."""
    def setUp(self):
        if connection.vendor != 'postgresql':
            self.fail('Concurrency tests must run against PostgreSQL (DB_ENGINE=postgres).')
        self.setup_store()
