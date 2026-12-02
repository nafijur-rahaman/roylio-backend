import logging

from rest_framework.throttling import BaseThrottle

from .models import AuditLog

logger = logging.getLogger('audit')


def record(request, action, target=None, target_id=None, actor=None, **metadata):
    """Write an audit row inside the caller's transaction and emit a structured log line.

    `request` is a DRF/Django request (actor and IP are taken from it) or None when `actor` is given.
    """
    user = actor if actor is not None else getattr(request, 'user', None)
    if user is not None and not getattr(user, 'is_authenticated', False):
        user = None
    ip = BaseThrottle().get_ident(request) if request is not None else None
    row = AuditLog.objects.create(
        actor=user, actor_email=getattr(user, 'email', ''), action=action,
        target_type=target._meta.label_lower if target is not None else '',
        target_id=str(target_id if target_id is not None else getattr(target, 'pk', '')),
        metadata=metadata, ip_address=ip)
    logger.info('audit', extra={'audit_action': action, 'actor_id': getattr(user, 'pk', None),
                                'target': f'{row.target_type}:{row.target_id}'})
    return row
