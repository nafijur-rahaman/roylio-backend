import contextvars
import json
import logging
import uuid

request_id_var = contextvars.ContextVar('request_id', default='-')

_RESERVED = set(logging.LogRecord('', 0, '', 0, '', (), None).__dict__) | {'message', 'asctime', 'request_id'}


class RequestIDFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line; extra= fields are included."""
    def format(self, record):
        data = {'time': self.formatTime(record, '%Y-%m-%dT%H:%M:%S%z'), 'level': record.levelname,
                'logger': record.name, 'message': record.getMessage(), 'request_id': getattr(record, 'request_id', '-')}
        for k, v in record.__dict__.items():
            if k not in _RESERVED:
                data[k] = v
        if record.exc_info:
            data['exc'] = self.formatException(record.exc_info)
        return json.dumps(data, default=str)


class RequestIDMiddleware:
    """Attach an X-Request-ID; a client-supplied value is accepted only if short and printable."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        rid = request.META.get('HTTP_X_REQUEST_ID', '')
        if not (0 < len(rid) <= 64 and rid.isprintable()):
            rid = uuid.uuid4().hex
        token = request_id_var.set(rid)
        try:
            response = self.get_response(request)
        finally:
            request_id_var.reset(token)
        response['X-Request-ID'] = rid
        return response
