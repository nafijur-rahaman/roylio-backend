import json
import re

from django.core.exceptions import ValidationError

BD_PHONE_RE = re.compile(r'^(?:\+?88)?(01[3-9]\d{8})$')


def normalize_bd_phone(value):
    """Return the canonical 11-digit Bangladesh mobile number (01XXXXXXXXX) or raise ValidationError."""
    cleaned = re.sub(r'[\s\-()]', '', value or '')
    match = BD_PHONE_RE.match(cleaned)
    if not match:
        raise ValidationError('Enter a valid Bangladesh mobile number, e.g. 01712345678 or +8801712345678.')
    return match.group(1)


def validate_bd_phone(value):
    normalize_bd_phone(value)


def _depth(value, level=1):
    if isinstance(value, dict):
        return max([_depth(v, level + 1) for v in value.values()] or [level])
    if isinstance(value, list):
        return max([_depth(v, level + 1) for v in value] or [level])
    return level


def validate_json_object(value, *, max_bytes, max_keys, max_depth, flat_scalars=False, max_value_len=None):
    """Bound the size/shape of user-supplied JSON objects (specifications, variant attributes)."""
    if not isinstance(value, dict):
        raise ValidationError('Expected an object.')
    if len(value) > max_keys:
        raise ValidationError(f'At most {max_keys} keys are allowed.')
    if len(json.dumps(value, ensure_ascii=False)) > max_bytes:
        raise ValidationError(f'Too large (limit {max_bytes} characters).')
    if _depth(value) > max_depth + 1:
        raise ValidationError(f'Nesting deeper than {max_depth} levels is not allowed.')
    for k, v in value.items():
        if not isinstance(k, str) or not k.strip() or len(k) > 60:
            raise ValidationError('Keys must be non-empty strings up to 60 characters.')
        if flat_scalars:
            if isinstance(v, (dict, list)) or v is None:
                raise ValidationError(f'Value for "{k}" must be a string, number or boolean.')
            if max_value_len and isinstance(v, str) and len(v) > max_value_len:
                raise ValidationError(f'Value for "{k}" is longer than {max_value_len} characters.')
    return value


def validate_specifications(value):
    return validate_json_object(value, max_bytes=8000, max_keys=50, max_depth=3)


def validate_variant_attributes(value):
    return validate_json_object(value, max_bytes=1000, max_keys=10, max_depth=1, flat_scalars=True, max_value_len=100)
