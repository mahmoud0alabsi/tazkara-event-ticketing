"""One shape for API errors: {"code", "detail", "fields"}."""

from django.core.exceptions import PermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler


class Conflict(exceptions.APIException):
    """The request does not fit the current state of what it would change."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current state."
    default_code = "conflict"


def api_exception_handler(exc, context):
    """DRF's handler, with the body reshaped. Status and headers are unchanged."""
    # DRF converts these itself, but without telling us the resulting code.
    if isinstance(exc, Http404):
        exc = exceptions.NotFound(*exc.args)
    elif isinstance(exc, PermissionDenied):
        exc = exceptions.PermissionDenied(*exc.args)

    response = exception_handler(exc, context)
    if response is None:
        # Not an API error: leave it to Django.
        return None

    fields = {}
    if isinstance(exc, exceptions.ValidationError):
        code, detail = "invalid", "Invalid input."
        _collect_field_errors(exc.detail, "", fields)
    elif isinstance(exc.detail, exceptions.ErrorDetail):
        code, detail = exc.detail.code, str(exc.detail)
    else:
        # An exception raised with a list or a dict instead of one message.
        code, detail = exc.default_code, str(exc.default_detail)

    response.data = {"code": code, "detail": detail, "fields": fields}
    return response


def _collect_field_errors(errors, path, fields):
    """Flatten nested errors into {"items.0.price": ["message", ...]}."""
    if isinstance(errors, dict):
        items = errors.items()
    elif isinstance(errors, list):
        items = []
        for index, error in enumerate(errors):
            if isinstance(error, (dict, list)):
                items.append((index, error))
            else:
                _collect_field_errors(error, path, fields)
    else:
        key = path or api_settings.NON_FIELD_ERRORS_KEY
        fields.setdefault(key, []).append(str(errors))
        return

    for name, nested in items:
        _collect_field_errors(nested, f"{path}.{name}" if path else str(name), fields)
