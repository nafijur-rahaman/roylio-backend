import time
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import override_settings
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from users.models import User, Address
from utils.validators import normalize_bd_phone
from .base import StoreTestCase, PASSWORD, link_param

NEW_PASSWORD = 'Brand-New-Passw0rd-42!'


def login(client, email='customer@example.com', password=PASSWORD):
    r = client.post('/api/v1/auth/login/', {'email': email, 'password': password}, format='json')
    assert r.status_code == 200, r.data
    return r.data


class EmailVerificationTests(StoreTestCase):
    def setUp(self): self.setup_store(); cache.clear()

    def register(self, email='new@example.com'):
        with self.captureOnCommitCallbacks(execute=True):
            return self.api().post('/api/v1/auth/register/', {'email': email, 'password': 'Completely-New-987!', 'phone': '+8801812345678'}, format='json')

    def test_register_sends_verification_and_verify_works(self):
        r = self.register(); self.assertEqual(r.status_code, 201)
        self.assertEqual(User.objects.get(email='new@example.com').phone, '01812345678')
        self.assertEqual(len(mail.outbox), 1); self.assertEqual(mail.outbox[0].to, ['new@example.com'])
        token = link_param(mail.outbox[0].body, 'token')
        self.assertFalse(User.objects.get(email='new@example.com').email_verified)
        self.assertEqual(self.api().post('/api/v1/auth/verify-email/', {'token': token}, format='json').status_code, 200)
        u = User.objects.get(email='new@example.com'); self.assertTrue(u.email_verified); self.assertIsNotNone(u.email_verified_at)
        self.assertEqual(self.api().post('/api/v1/auth/verify-email/', {'token': token}, format='json').status_code, 200)  # idempotent

    def test_tampered_expired_and_email_bound_tokens_rejected(self):
        self.register(); token = link_param(mail.outbox[0].body, 'token')
        self.assertEqual(self.api().post('/api/v1/auth/verify-email/', {'token': token + 'x'}, format='json').status_code, 400)
        with mock.patch('django.core.signing.time.time', return_value=time.time() + 90000):
            self.assertEqual(self.api().post('/api/v1/auth/verify-email/', {'token': token}, format='json').status_code, 400)
        User.objects.filter(email='new@example.com').update(email='changed@example.com')  # token is bound to the old address
        self.assertEqual(self.api().post('/api/v1/auth/verify-email/', {'token': token}, format='json').status_code, 400)

    def test_resend_verification(self):
        self.register(); mail.outbox.clear()
        u = User.objects.get(email='new@example.com'); client = self.api(u)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(client.post('/api/v1/auth/resend-verification/').status_code, 202)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.api().post('/api/v1/auth/resend-verification/').status_code, 401)
        self.assertEqual(self.api(self.customer).post('/api/v1/auth/resend-verification/').data['detail'], 'Email already verified.')

    def test_unverified_user_cannot_checkout(self):
        u = self.make_user('unverified@example.com', verified=False)
        c = self.api(u); c.post('/api/v1/cart/items/', {'variant_id': self.variant.pk, 'quantity': 1}, format='json')
        a = Address.objects.create(user=u, recipient='R', phone='01712345678', line1='L', city='C')
        r = c.post('/api/v1/checkout/', {'address_id': a.pk}, format='json', HTTP_IDEMPOTENCY_KEY='k')
        self.assertEqual(r.status_code, 403); self.assertEqual(r.data['detail'].code, 'email_not_verified')


class PasswordTests(StoreTestCase):
    def setUp(self): self.setup_store(); cache.clear()

    def request_reset(self, email):
        with self.captureOnCommitCallbacks(execute=True):
            return self.api().post('/api/v1/auth/password-reset/', {'email': email}, format='json')

    def test_reset_request_does_not_reveal_accounts(self):
        known = self.request_reset('customer@example.com'); unknown = self.request_reset('nobody@example.com')
        self.assertEqual((known.status_code, known.data), (unknown.status_code, unknown.data)); self.assertEqual(known.status_code, 202)
        self.assertEqual([m.to for m in mail.outbox], [['customer@example.com']])

    @override_settings(PASSWORD_RESET_COOLDOWN=60)
    def test_reset_cooldown_limits_mail_flood(self):
        cache.clear(); self.request_reset('customer@example.com'); self.request_reset('customer@example.com')
        self.assertEqual(len(mail.outbox), 1)

    def test_full_reset_revokes_sessions_and_token_is_single_use(self):
        tokens = login(self.api())
        self.request_reset('customer@example.com')
        uid, token = link_param(mail.outbox[0].body, 'uid'), link_param(mail.outbox[0].body, 'token')
        r = self.api().post('/api/v1/auth/password-reset/confirm/', {'uid': uid, 'token': token, 'new_password': NEW_PASSWORD}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.api().post('/api/v1/auth/password-reset/confirm/', {'uid': uid, 'token': token, 'new_password': NEW_PASSWORD + 'a'}, format='json').status_code, 400)
        self.assertEqual(self.api().post('/api/v1/auth/login/', {'email': 'customer@example.com', 'password': PASSWORD}, format='json').status_code, 401)
        login(self.api(), password=NEW_PASSWORD)
        # old refresh is blacklisted, old access token no longer accepted
        self.assertEqual(self.api().post('/api/v1/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json').status_code, 401)
        c = self.api(); c.credentials(HTTP_AUTHORIZATION='Bearer ' + tokens['access'])
        self.assertEqual(c.get('/api/v1/auth/me/').status_code, 401)
        self.assertTrue(BlacklistedToken.objects.exists())

    def test_reset_rejects_bad_expired_and_weak(self):
        self.request_reset('customer@example.com')
        uid, token = link_param(mail.outbox[0].body, 'uid'), link_param(mail.outbox[0].body, 'token')
        post = lambda **kw: self.api().post('/api/v1/auth/password-reset/confirm/', {'uid': uid, 'token': token, 'new_password': NEW_PASSWORD, **kw}, format='json')
        self.assertEqual(post(token='bad-token').status_code, 400)
        self.assertEqual(post(uid='AAAA').status_code, 400)
        self.assertEqual(post(new_password='12345678').status_code, 400)
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertEqual(post().status_code, 400)
        self.assertEqual(post().status_code, 200)

    def test_password_change(self):
        tokens = login(self.api()); c = self.api(self.customer)
        self.assertEqual(c.post('/api/v1/auth/password-change/', {'old_password': 'wrong', 'new_password': NEW_PASSWORD}, format='json').status_code, 400)
        self.assertEqual(c.post('/api/v1/auth/password-change/', {'old_password': PASSWORD, 'new_password': '123'}, format='json').status_code, 400)
        self.assertEqual(self.api().post('/api/v1/auth/password-change/', {}, format='json').status_code, 401)
        self.assertEqual(c.post('/api/v1/auth/password-change/', {'old_password': PASSWORD, 'new_password': NEW_PASSWORD}, format='json').status_code, 200)
        self.assertEqual(self.api().post('/api/v1/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json').status_code, 401)
        old = self.api(); old.credentials(HTTP_AUTHORIZATION='Bearer ' + tokens['access'])
        self.assertEqual(old.get('/api/v1/auth/me/').status_code, 401)
        fresh = login(self.api(), password=NEW_PASSWORD)
        new = self.api(); new.credentials(HTTP_AUTHORIZATION='Bearer ' + fresh['access'])
        self.assertEqual(new.get('/api/v1/auth/me/').status_code, 200)

    def test_auth_endpoints_are_throttled(self):
        cache.clear()
        with mock.patch.object(ScopedRateThrottle, 'THROTTLE_RATES', {'auth': '2/min'}):
            codes = [self.api().post('/api/v1/auth/login/', {'email': 'customer@example.com', 'password': 'x'}, format='json').status_code for _ in range(3)]
        cache.clear()
        self.assertEqual(codes, [401, 401, 429])


class PhoneAndAddressTests(StoreTestCase):
    def setUp(self): self.setup_store(); self.c = self.api(self.customer)

    def addr(self, **kw):
        return self.c.post('/api/v1/addresses/', {'recipient': 'R', 'phone': '01912345678', 'line1': 'L', 'city': 'C', **kw}, format='json')

    def test_phone_validation_and_normalisation(self):
        for good, canon in [('01712345678', '01712345678'), ('+8801712345678', '01712345678'), ('8801712345678', '01712345678'), ('017 1234-5678', '01712345678')]:
            self.assertEqual(normalize_bd_phone(good), canon)
        for bad in ['abc', '0171234567', '02012345678', '01212345678', '+9101712345678']:
            self.assertEqual(self.addr(phone=bad).status_code, 400, bad)
        self.assertEqual(self.c.patch('/api/v1/auth/me/', {'phone': 'nope'}, format='json').status_code, 400)
        self.assertEqual(self.c.patch('/api/v1/auth/me/', {'phone': '+8801712345678'}, format='json').data['phone'], '01712345678')
        self.assertEqual(self.addr(phone='+8801912345678').data['phone'], '01912345678')

    def test_default_address_rules(self):
        second = self.addr(); self.assertEqual(second.status_code, 201); self.assertFalse(second.data['is_default'])  # existing default kept
        third = self.addr(is_default=True); self.assertTrue(third.data['is_default'])
        self.assertEqual(Address.objects.filter(user=self.customer, is_default=True).count(), 1)
        r = self.c.post(f"/api/v1/addresses/{second.data['id']}/set-default/"); self.assertTrue(r.data['is_default'])
        self.assertEqual(Address.objects.get(is_default=True, user=self.customer).pk, second.data['id'])
        self.assertEqual(self.c.patch(f"/api/v1/addresses/{second.data['id']}/", {'is_default': False}, format='json').status_code, 400)
        self.c.delete(f"/api/v1/addresses/{second.data['id']}/")  # deleting the default promotes another
        self.assertEqual(Address.objects.filter(user=self.customer, is_default=True).count(), 1)
        self.assertEqual(self.api(self.other).post(f"/api/v1/addresses/{third.data['id']}/set-default/").status_code, 404)

    def test_first_address_becomes_default(self):
        r = self.api(self.other).post('/api/v1/addresses/', {'recipient': 'R', 'phone': '01912345678', 'line1': 'L', 'city': 'C'}, format='json')
        self.assertTrue(r.data['is_default'])

    @override_settings(MAX_ADDRESSES_PER_USER=2)
    def test_address_limit(self):
        self.assertEqual(self.addr().status_code, 201)
        r = self.addr(); self.assertEqual(r.status_code, 400)

    def test_checkout_uses_default_address(self):
        self.c.post('/api/v1/cart/items/', {'variant_id': self.variant.pk, 'quantity': 1}, format='json')
        r = self.c.post('/api/v1/checkout/', {}, format='json', HTTP_IDEMPOTENCY_KEY='dflt')
        self.assertEqual(r.status_code, 201); self.assertEqual(r.data['address']['line1'], 'Road 1')
        Address.objects.filter(user=self.customer).delete()
        self.c.post('/api/v1/cart/items/', {'variant_id': self.variant.pk, 'quantity': 1}, format='json')
        self.assertEqual(self.c.post('/api/v1/checkout/', {}, format='json', HTTP_IDEMPOTENCY_KEY='none').status_code, 400)

    def test_db_allows_only_one_default_address(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Address.objects.create(user=self.customer, recipient='R', phone='01712345678', line1='L', city='C', is_default=True)
