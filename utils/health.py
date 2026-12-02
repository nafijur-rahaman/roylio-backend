import logging

from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse

logger = logging.getLogger(__name__)


def live(request):
    """Liveness: the process answers."""
    return JsonResponse({'status': 'ok'})


def ready(request):
    """Readiness: database and cache must both answer (503 otherwise)."""
    checks = {}
    try:
        with connection.cursor() as cur:
            cur.execute('SELECT 1')
        checks['database'] = 'ok'
    except Exception:
        logger.exception('readiness_database_failed')
        checks['database'] = 'error'
    try:
        cache.set('health:ping', '1', 5)
        checks['cache'] = 'ok' if cache.get('health:ping') == '1' else 'error'
    except Exception:
        logger.exception('readiness_cache_failed')
        checks['cache'] = 'error'
    ok = all(v == 'ok' for v in checks.values())
    return JsonResponse({'status': 'ok' if ok else 'unavailable', 'checks': checks}, status=200 if ok else 503)
