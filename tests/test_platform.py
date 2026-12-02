import json
import os
import subprocess
import sys
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.db import connection
from django.test import override_settings

from .base import StoreTestCase

ROOT = Path(__file__).resolve().parent.parent
GOOD_PROD_ENV = {
    'DJANGO_DEBUG': '0', 'DJANGO_SECRET_KEY': 'x' * 60 + 'Zq9!', 'DJANGO_ALLOWED_HOSTS': 'shop.example.com',
    'DB_ENGINE': 'postgres', 'DB_PASSWORD': 'pw', 'REDIS_URL': 'redis://localhost:6379/0', 'EMAIL_HOST': 'smtp.example.com',
    'DEFAULT_FROM_EMAIL': 'Shop <orders@shop.example.com>', 'FRONTEND_URL': 'https://shop.example.com',
    'CORS_ALLOWED_ORIGINS': 'https://shop.example.com', 'NUM_PROXIES': '1', 'TRUST_PROXY_HTTPS': '1',
}


def load_settings(overrides):
    """Import the settings module in a clean interpreter (production checks run at import time)."""
    env = {k: v for k, v in os.environ.items() if k not in GOOD_PROD_ENV and not k.startswith(('DB_', 'EMAIL_', 'DJANGO_'))}
    env.update(GOOD_PROD_ENV); env.update(overrides)
    code = 'import roylio_backend.settings as s; print(s.NUM_PROXIES, s.DEBUG, s.SECURE_SSL_REDIRECT)'
    return subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True)


class ProductionConfigTests(StoreTestCase):
    def test_valid_production_environment_loads(self):
        r = load_settings({}); self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(r.stdout.split(), ['1', 'False', 'True'])

    def test_debug_defaults_to_off(self):
        env = dict(GOOD_PROD_ENV); env.pop('DJANGO_DEBUG')
        r = load_settings({'DJANGO_DEBUG': ''}); self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(r.stdout.split()[1], 'False')

    def test_each_production_requirement_is_enforced(self):
        for var, bad in [('DJANGO_SECRET_KEY', 'dev-only-insecure-key'), ('DJANGO_SECRET_KEY', 'short'), ('DJANGO_ALLOWED_HOSTS', ''),
                         ('DB_PASSWORD', ''), ('REDIS_URL', ''), ('EMAIL_HOST', ''), ('DEFAULT_FROM_EMAIL', 'Shop <noreply@localhost>'),
                         ('FRONTEND_URL', 'http://shop.example.com'), ('CORS_ALLOWED_ORIGINS', ''), ('NUM_PROXIES', ''), ('DB_ENGINE', 'sqlite')]:
            r = load_settings({var: bad}); self.assertNotEqual(r.returncode, 0, f'{var}={bad!r} should be rejected'); self.assertIn('ImproperlyConfigured', r.stderr, var)

    def test_proxy_topology_is_explicit_not_hardcoded(self):
        self.assertEqual(load_settings({'NUM_PROXIES': '0'}).stdout.split()[0], '0')
        self.assertEqual(load_settings({'NUM_PROXIES': '2'}).stdout.split()[0], '2')
        r = load_settings({'NUM_PROXIES': '1', 'TRUST_PROXY_HTTPS': '0'}); self.assertNotEqual(r.returncode, 0)   # redirect loop guard
        self.assertEqual(load_settings({'NUM_PROXIES': '1', 'TRUST_PROXY_HTTPS': '0', 'SECURE_SSL_REDIRECT': '0'}).returncode, 0)


class OperationalEndpointTests(StoreTestCase):
    def test_api_root_lists_endpoints(self):
        r = self.api().get('/api/v1/'); self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data['resources']['products'].endswith('/api/v1/products/')); self.assertIn('password-reset', ' '.join(r.data['auth']))

    def test_liveness_and_readiness(self):
        self.assertEqual(self.api().get('/health/').status_code, 200)
        r = self.api().get('/health/ready/'); self.assertEqual(r.status_code, 200); self.assertEqual(r.json()['checks'], {'database': 'ok', 'cache': 'ok'})
        with mock.patch('utils.health.cache.get', return_value=None):
            r = self.api().get('/health/ready/'); self.assertEqual((r.status_code, r.json()['checks']['cache']), (503, 'error'))
        with mock.patch.object(connection, 'cursor', side_effect=RuntimeError('db down')):
            self.assertEqual(self.api().get('/health/ready/').status_code, 503)

    def test_swagger_access_rules(self):
        self.setup_store()
        with override_settings(API_DOCS_PUBLIC=True):
            self.assertEqual(self.api().get('/api/docs/').status_code, 200); self.assertEqual(self.api().get('/api/schema/').status_code, 200)
        with override_settings(API_DOCS_PUBLIC=False):
            self.assertIn(self.api().get('/api/schema/').status_code, (401, 403)); self.assertIn(self.api().get('/api/docs/').status_code, (401, 403))
            c = self.api(); c.force_login(self.staff)
            self.assertEqual(c.get('/api/schema/').status_code, 200)
            c2 = self.api(); c2.force_login(self.customer); self.assertEqual(c2.get('/api/schema/').status_code, 403)

    def test_openapi_schema_is_valid_and_complete(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'schema.json'; err = StringIO()
            call_command('spectacular', '--validate', '--fail-on-warn', '--format', 'openapi-json', '--file', str(out), stderr=err)
            self.assertEqual(err.getvalue().strip(), '')
            paths = json.loads(out.read_text())['paths']
        for p in ['/api/v1/auth/verify-email/', '/api/v1/auth/password-reset/', '/api/v1/auth/password-reset/confirm/', '/api/v1/auth/password-change/',
                  '/api/v1/auth/resend-verification/', '/api/v1/addresses/{id}/set-default/', '/api/v1/orders/{id}/invoice/', '/api/v1/staff/orders/{id}/receive-return/',
                  '/api/v1/staff/orders/{id}/shipping/', '/api/v1/staff/orders/{id}/collect-cod/', '/api/v1/staff/variants/low-stock/', '/api/v1/staff/variants/{id}/adjust-stock/',
                  '/api/v1/staff/stock-movements/', '/api/v1/', '/api/v1/cart/', '/api/v1/auth/logout/']:
            self.assertIn(p, paths)

    def test_request_id_header_and_json_logs(self):
        r = self.api().get('/health/', HTTP_X_REQUEST_ID='abc-123'); self.assertEqual(r['X-Request-ID'], 'abc-123')
        self.assertEqual(len(self.api().get('/health/', HTTP_X_REQUEST_ID='x' * 100)['X-Request-ID']), 32)
        import logging
        from utils.logging import JsonFormatter
        rec = logging.LogRecord('t', logging.INFO, __file__, 1, 'hello %s', ('w',), None); rec.order = 5
        data = json.loads(JsonFormatter().format(rec)); self.assertEqual((data['message'], data['order'], data['level']), ('hello w', 5, 'INFO'))
