import calendar
import json
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.utils import timezone


def normalize_text(value):
    if value is None:
        return ''
    return ' '.join(str(value).strip().split())


def dates_overlap(start_a, end_a, start_b, end_b, inclusive=False):
    if inclusive:
        return start_a <= end_b and start_b <= end_a
    return start_a < end_b and start_b < end_a


def reservation_overlaps_indisponibilite(date_arrivee, date_depart, ind_debut, ind_fin):
    return date_arrivee <= ind_fin and ind_debut < date_depart


def parse_iso_date(value, field_name='date'):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValidationError({field_name: f'Invalid date for {field_name}.'})
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValidationError({field_name: f'ISO format expected (YYYY-MM-DD) for {field_name}.'}) from exc


def parse_iso_datetime(value, field_name='datetime'):
    if isinstance(value, datetime):
        if timezone.is_naive(value):
            return timezone.make_aware(value, timezone.get_current_timezone())
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValidationError({field_name: f'Invalid date and time for {field_name}.'})
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValidationError({field_name: f'ISO format expected for {field_name}.'}) from exc
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def parse_decimal(value, field_name='montant'):
    if value is None or value == '':
        raise ValidationError({field_name: f'Numeric value required for {field_name}.'})
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({field_name: f'Invalid decimal value for {field_name}.'}) from exc


def parse_positive_int(value, field_name='value'):
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: f'Positive integer required for {field_name}.'}) from exc
    if parsed < 1:
        raise ValidationError({field_name: f'{field_name} must be greater than or equal to 1.'})
    return parsed


def parse_non_negative_int(value, field_name='value'):
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: f'Non-negative integer required for {field_name}.'}) from exc
    if parsed < 0:
        raise ValidationError({field_name: f'{field_name} must be greater than or equal to 0.'})
    return parsed


def parse_int(value, field_name='value'):
    if isinstance(value, bool) or value is None or value == '':
        raise ValidationError({field_name: f'Integer required for {field_name}.'})
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: f'Invalid integer for {field_name}.'}) from exc


def parse_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ('true', '1', 'oui', 'yes'):
            return True
        if lowered in ('false', '0', 'non', 'no'):
            return False
    return bool(value)


def parse_json_body(request):
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError('Invalid JSON body.') from exc
    if not isinstance(data, dict):
        raise ValidationError('A JSON object is expected.')
    return data


def add_months(base_date, months):
    total_months = (base_date.month - 1) + months
    year = base_date.year + total_months // 12
    month = (total_months % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(base_date.day, last_day))


def serialize_date(value):
    return value.isoformat() if value is not None else None


def serialize_datetime(value):
    return value.isoformat() if value is not None else None


def serialize_decimal(value):
    return str(value) if value is not None else None
