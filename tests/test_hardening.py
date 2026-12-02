"""Final hardening regressions: token versioning, notification recovery, admin bypass, proxy trust."""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, RequestFactory, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import BaseThrottle, ScopedRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken

from audit.models import AuditLog
from orders.models import Order
from orders.tasks import send_order_confirmation
from products.models import Variant, StockMovement
from users.models import User
from users.tasks import send_verification_email
from .base import StoreTestCase, PASSWORD, link_param

NEW_PASSWORD = 'Brand-New-Passw0rd-42!'


def login(client, email='customer@example.com', password=PASSWORD):
    r = client.post('/api/v1/auth/login/', {'email': email, 'password': password}, format='json')
    assert r.status_code == 200, r.data
    return r.data


def bearer(access):
    c = APIClient(); c.credentials(HTTP_AUTHORIZATION='Bearer ' + access); return c


class TokenVersionTests(StoreTestCase):
    """No sleeps anywhere: invalidation is exact even within the same second."""
    def setUp(self): self.setup_store(); cache.clear()

    def two_sessions(self):
        return login(self.api()), login(self.api())

    def assert_dead(self, tokens):
        self.assertEqual(bearer(tokens['access']).get('/api/v1/auth/me/').status_code, 401)
        self.assertEqual(self.api().post('/api/v1/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json').status_code, 401)

    def assert_alive(self, tokens):
        self.assertEqual(bearer(tokens['access']).get('/api/v1/auth/me/').status_code, 200)
        self.assertEqual(self.api().post('/api/v1/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json').status_code, 200)

    def test_tokens_carry_the_version_claim(self):
        t = login(self.api()); self.assertEqual(RefreshToken(t['refresh'])['tv'], 0)
        from rest_framework_simplejwt.tokens import AccessToken
        self.assertEqual(AccessToken(t['access'])['tv'], 0)

    def test_password_change_kills_every_session_immediately(self):
        a, b = self.two_sessions(); self.assert_alive(a)
        r = bearer(b['access']).post('/api/v1/auth/password-change/', {'old_password': PASSWORD, 'new_password': NEW_PASSWORD}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assert_dead(a); self.assert_dead(b)                       # both sessions, same second
        fresh = login(self.api(), password=NEW_PASSWORD); self.assert_alive(fresh)   # a new login in the same second works
        self.assertEqual(User.objects.get(pk=self.customer.pk).token_version, 1)

    def test_password_reset_kills_every_session_immediately(self):
        a, b = self.two_sessions()
        with self.captureOnCommitCallbacks(execute=True):
            self.api().post('/api/v1/auth/password-reset/', {'email': 'customer@example.com'}, format='json')
        uid, token = link_param(mail.outbox[-1].body, 'uid'), link_param(mail.outbox[-1].body, 'token')
        r = self.api().post('/api/v1/auth/password-reset/confirm/', {'uid': uid, 'token': token, 'new_password': NEW_PASSWORD}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assert_dead(a); self.assert_dead(b); self.assert_alive(login(self.api(), password=NEW_PASSWORD))

    def test_any_password_change_path_bumps_version_but_other_saves_do_not(self):
        t = login(self.api())
        u = User.objects.get(pk=self.customer.pk); u.last_name = 'X'; u.save(); u.save(update_fields=['last_login'])
        self.assert_alive(t); self.assertEqual(User.objects.get(pk=u.pk).token_version, 0)
        u.set_password(NEW_PASSWORD); u.save()                         # shell / management-command style change
        self.assert_dead(t); self.assertEqual(User.objects.get(pk=u.pk).token_version, 1)
        u = User.objects.get(pk=u.pk); u.set_password('Another-Passw0rd-77!'); u.save(update_fields=['password'])
        self.assertEqual(User.objects.get(pk=u.pk).token_version, 2)

    def test_legacy_tokens_without_claim_work_until_the_first_bump(self):
        refresh = RefreshToken.for_user(self.customer); refresh.payload.pop('tv', None)
        legacy = {'refresh': str(refresh), 'access': str(refresh.access_token)}
        self.assert_alive(legacy)
        u = User.objects.get(pk=self.customer.pk); u.set_password(NEW_PASSWORD); u.save()
        self.assert_dead(legacy)

    def test_deactivated_user_cannot_refresh(self):
        t = login(self.api()); User.objects.filter(pk=self.customer.pk).update(is_active=False)
        self.assertEqual(self.api().post('/api/v1/auth/token/refresh/', {'refresh': t['refresh']}, format='json').status_code, 401)
        self.assertEqual(bearer(t['access']).get('/api/v1/auth/me/').status_code, 401)

    def test_rotation_keeps_the_claim(self):
        t = login(self.api()); r = self.api().post('/api/v1/auth/token/refresh/', {'refresh': t['refresh']}, format='json')
        self.assertEqual(RefreshToken(r.data['refresh'])['tv'], 0); self.assert_alive({'access': r.data['access'], 'refresh': r.data['refresh']})


class NotificationRecoveryTests(StoreTestCase):
    def setUp(self): self.setup_store(); cache.clear()

    def checkout(self, key='k'):
        c = self.api(self.customer); c.post('/api/v1/cart/items/', {'variant_id': self.variant.pk, 'quantity': 1}, format='json')
        with self.captureOnCommitCallbacks(execute=True):
            return c.post('/api/v1/checkout/', {'address_id': self.address.pk}, format='json', HTTP_IDEMPOTENCY_KEY=key)

    def test_broker_outage_falls_back_to_inline_send(self):
        with mock.patch.object(send_verification_email, 'delay', side_effect=ConnectionError('redis down')):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.api().post('/api/v1/auth/register/', {'email': 'n@example.com', 'password': 'Completely-New-987!'}, format='json').status_code, 201)
        self.assertEqual([m.to for m in mail.outbox], [['n@example.com']])
        mail.outbox.clear()
        with mock.patch.object(send_order_confirmation, 'delay', side_effect=ConnectionError('redis down')):
            r = self.checkout()
        self.assertEqual(r.status_code, 201); self.assertEqual(len(mail.outbox), 1)
        self.assertIsNotNone(Order.objects.get().confirmation_email_sent_at)

    def test_broker_and_smtp_outage_never_breaks_the_request_and_is_logged(self):
        with mock.patch.object(send_order_confirmation, 'delay', side_effect=ConnectionError('redis down')), \
             mock.patch('orders.tasks.send_text_email', side_effect=OSError('smtp down')), self.assertLogs('utils.tasks', 'ERROR') as logs:
            r = self.checkout()
        self.assertEqual(r.status_code, 201); self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(any('task_inline_fallback_failed' in line for line in logs.output))
        self.assertIsNone(Order.objects.get().confirmation_email_sent_at)             # stays recoverable

    def test_sweep_command_recovers_unsent_confirmations_only_when_eligible(self):
        with mock.patch.object(send_order_confirmation, 'delay', side_effect=ConnectionError), mock.patch('orders.tasks.send_text_email', side_effect=OSError):
            ids = [self.checkout(f'k{i}').data['id'] for i in range(5)]
        sent, cancelled, old, fresh, normal = ids
        Order.objects.filter(pk=cancelled).update(status='cancelled')
        Order.objects.filter(pk=old).update(created_at=timezone.now() - timedelta(hours=100))
        Order.objects.filter(pk=fresh).update(created_at=timezone.now())
        Order.objects.filter(pk=sent).update(confirmation_email_sent_at=timezone.now())
        Order.objects.exclude(pk=fresh).update(created_at=timezone.now() - timedelta(minutes=30))
        Order.objects.filter(pk=old).update(created_at=timezone.now() - timedelta(hours=100))
        out = StringIO(); call_command('resend_pending_order_emails', stdout=out)
        self.assertEqual({m.subject.split()[-1] for m in mail.outbox}, {Order.objects.get(pk=normal).number}); self.assertIn('1 confirmation', out.getvalue())
        call_command('resend_pending_order_emails', stdout=StringIO()); self.assertEqual(len(mail.outbox), 1)     # idempotent
        call_command('resend_pending_order_emails', '--older-than-minutes', '0', '--inline', stdout=StringIO())
        self.assertEqual(len(mail.outbox), 2)                                                                    # the fresh one, never cancelled/old
        self.assertIsNone(Order.objects.get(pk=cancelled).confirmation_email_sent_at); self.assertIsNone(Order.objects.get(pk=old).confirmation_email_sent_at)


class AdminBypassTests(StoreTestCase):
    def setUp(self):
        self.setup_store(); self.oid = self.place_order()
        self.web = Client(); self.web.force_login(self.staff)

    def test_security_sections_are_superuser_only(self):
        self.staff.user_permissions.add(*Permission.objects.filter(codename__in=['change_group', 'add_group', 'view_group', 'delete_group', 'change_permission', 'view_permission',
                                                                                 'view_outstandingtoken', 'delete_outstandingtoken', 'change_blacklistedtoken']))
        for url in ('/admin/auth/group/', '/admin/auth/group/add/', '/admin/token_blacklist/outstandingtoken/', '/admin/token_blacklist/blacklistedtoken/'):
            self.assertEqual(self.web.get(url).status_code, 403, url)
        su = User.objects.create_superuser('root@example.com', PASSWORD); sc = Client(); sc.force_login(su)
        self.assertEqual(sc.get('/admin/auth/group/').status_code, 200)

    def test_domain_data_is_read_only_even_for_full_permission_staff_and_superusers(self):
        self.staff.user_permissions.add(*Permission.objects.filter(codename__regex='^(add|change|delete)_(variant|stockmovement|order|payment|auditlog|orderevent|paymenttransaction|product|brand|category)$'))
        su = User.objects.create_superuser('root@example.com', PASSWORD); sc = Client(); sc.force_login(su)
        v = self.variant.pk; o = self.oid
        for client in (self.web, sc):
            for url in (f'/admin/products/variant/{v}/change/', '/admin/products/variant/add/', f'/admin/products/variant/{v}/delete/',
                        '/admin/products/stockmovement/add/', f'/admin/orders/order/{o}/change/', f'/admin/orders/order/{o}/delete/',
                        '/admin/payments/payment/add/', '/admin/audit/auditlog/add/', '/admin/products/product/add/', '/admin/categories/category/add/'):
                r = client.post(url, {})
                self.assertEqual(r.status_code, 403, url)
        # bulk "delete selected" action is not offered
        r = self.web.post('/admin/products/variant/', {'action': 'delete_selected', '_selected_action': [v], 'post': 'yes'})
        self.assertTrue(Variant.objects.filter(pk=v).exists())
        self.assertEqual(StockMovement.objects.filter(variant_id=v).count(), 1)                           # ledger untouched

    def test_read_access_follows_group_permissions(self):
        order_mgr = Client(); order_mgr.force_login(self.make_staff('om@example.com', ['Order Manager']))
        self.assertEqual(order_mgr.get('/admin/orders/order/').status_code, 200)
        self.assertEqual(order_mgr.get('/admin/products/variant/').status_code, 403)
        self.assertEqual(order_mgr.get('/admin/audit/auditlog/').status_code, 403)

    def test_staff_cannot_escalate_through_the_user_admin(self):
        self.staff.user_permissions.add(*Permission.objects.filter(codename__in=['change_user', 'view_user']))
        root = User.objects.create_superuser('root@example.com', PASSWORD)
        self.assertNotEqual(self.web.get(f'/admin/users/user/{root.pk}/change/').status_code, 200)            # superusers are hidden
        self.assertNotEqual(self.web.post(f'/admin/users/user/{root.pk}/password/', {'password1': NEW_PASSWORD, 'password2': NEW_PASSWORD}).status_code, 200)
        self.assertTrue(User.objects.get(pk=root.pk).check_password(PASSWORD))
        form = {'email': self.customer.email, 'first_name': 'Edited', 'last_name': '', 'phone': '', 'is_active': 'on',
                'is_staff': 'on', 'is_superuser': 'on', 'email_verified': 'on', 'groups': [self.staff.groups.first().pk]}
        self.assertEqual(self.web.post(f'/admin/users/user/{self.customer.pk}/change/', form).status_code, 302)
        c = User.objects.get(pk=self.customer.pk)
        self.assertEqual((c.first_name, c.is_staff, c.is_superuser, c.groups.count()), ('Edited', False, False, 0))
        self.assertTrue(AuditLog.objects.filter(action='user.admin_update', target_id=str(c.pk)).exists())
        self.assertEqual(self.web.post(f'/admin/users/user/{self.customer.pk}/delete/', {'post': 'yes'}).status_code, 403)
        self.assertTrue(User.objects.filter(pk=c.pk).exists())

    def test_admin_password_change_revokes_sessions_and_is_audited(self):
        self.staff.user_permissions.add(*Permission.objects.filter(codename__in=['change_user', 'view_user']))
        tokens = login(self.api())
        r = self.web.post(f'/admin/users/user/{self.customer.pk}/password/', {'password1': NEW_PASSWORD, 'password2': NEW_PASSWORD})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(bearer(tokens['access']).get('/api/v1/auth/me/').status_code, 401)
        self.assertEqual(self.api().post('/api/v1/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json').status_code, 401)
        self.assertTrue(AuditLog.objects.filter(action='user.admin_password_changed', target_id=str(self.customer.pk)).exists())

    def test_superuser_group_edit_is_audited(self):
        su = User.objects.create_superuser('root@example.com', PASSWORD); sc = Client(); sc.force_login(su)
        from django.contrib.auth.models import Group
        g = Group.objects.get(name='Order Manager')
        data = {'name': g.name, 'permissions': list(g.permissions.values_list('pk', flat=True))}
        self.assertEqual(sc.post(f'/admin/auth/group/{g.pk}/change/', data).status_code, 302)
        self.assertTrue(AuditLog.objects.filter(action='group.updated').exists())


class ProxyTrustTests(StoreTestCase):
    def setUp(self): self.setup_store(); cache.clear()

    def ident(self, num_proxies, xff, remote='10.0.0.9'):
        with override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, 'NUM_PROXIES': num_proxies}):
            extra = {'HTTP_X_FORWARDED_FOR': xff} if xff else {}
            return BaseThrottle().get_ident(RequestFactory().get('/', REMOTE_ADDR=remote, **extra))

    def test_client_ip_resolution_by_topology(self):
        self.assertEqual(self.ident(0, '6.6.6.6'), '10.0.0.9')                                    # direct: header ignored entirely
        self.assertEqual(self.ident(0, None), '10.0.0.9')
        self.assertEqual(self.ident(1, '6.6.6.6, 5.5.5.5, 203.0.113.5'), '203.0.113.5')           # spoofed prefix ignored
        self.assertEqual(self.ident(2, '6.6.6.6, 203.0.113.5, 172.16.0.1'), '203.0.113.5')
        self.assertEqual(self.ident(1, None), '10.0.0.9')                                         # no header: socket address

    def hits(self, num_proxies, headers):
        out = []
        with override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, 'NUM_PROXIES': num_proxies}), \
             mock.patch.object(ScopedRateThrottle, 'THROTTLE_RATES', {'auth': '2/min'}):
            cache.clear()
            for h in headers:
                out.append(self.api().post('/api/v1/auth/login/', {'email': 'customer@example.com', 'password': 'x'}, format='json', **h).status_code)
        cache.clear(); return out

    def test_spoofed_forwarded_for_cannot_dodge_the_limit(self):
        spoof = [{'HTTP_X_FORWARDED_FOR': f'9.9.9.{i}'} for i in range(4)]
        self.assertEqual(self.hits(0, spoof), [401, 401, 429, 429])                               # direct exposure: all one client
        behind = [{'HTTP_X_FORWARDED_FOR': f'9.9.9.{i}, 203.0.113.5'} for i in range(4)]
        self.assertEqual(self.hits(1, behind), [401, 401, 429, 429])                              # one proxy: rightmost hop wins
        other_clients = [{'HTTP_X_FORWARDED_FOR': f'203.0.113.{i}'} for i in range(4)]
        self.assertEqual(self.hits(1, other_clients), [401, 401, 401, 401])                       # genuinely different clients are not lumped

    def test_audit_ip_uses_the_same_trusted_address(self):
        with override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, 'NUM_PROXIES': 1}):
            self.api(self.staff).post('/api/v1/staff/brands/', {'name': 'A', 'slug': 'a'}, format='json', HTTP_X_FORWARDED_FOR='6.6.6.6, 203.0.113.5')
        self.assertEqual(AuditLog.objects.get(action='products.brand.create').ip_address, '203.0.113.5')
