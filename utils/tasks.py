import logging

from django.db import transaction

logger = logging.getLogger(__name__)


def dispatch_on_commit(task, *args, **kwargs):
    """Queue a Celery task only after the surrounding DB transaction commits.

    Reliability ladder when the broker is unreachable (publication fails):
      1. log the failure,
      2. run the task once inline in this process so the email still goes out (requires SMTP, not Redis),
      3. if that also fails, log it; order confirmations remain recoverable with
         `manage.py resend_pending_order_emails`, and verification/reset mails by the user re-requesting.
    A notification problem must never turn an already-committed operation into an error response.
    """
    name = getattr(task, 'name', str(task))

    def _send():
        try:
            task.delay(*args, **kwargs)
            return
        except Exception:
            logger.exception('task_dispatch_failed', extra={'task': name})
        try:
            task.run(*args, **kwargs)
            logger.warning('task_ran_inline_after_broker_failure', extra={'task': name})
        except Exception:
            logger.exception('task_inline_fallback_failed', extra={'task': name})
    transaction.on_commit(_send)
