"""One error format for the whole API (plan §13): {"code", "message", "field_errors"}.

The frontend's ApiError (src/api/client.ts) reads exactly these keys.
"""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions
from rest_framework.exceptions import ErrorDetail
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler

VALIDATION_MESSAGE = "Check the highlighted fields."


def _messages(detail) -> list[str]:
    if isinstance(detail, dict):
        return [m for value in detail.values() for m in _messages(value)]
    if isinstance(detail, list):
        return [m for value in detail for m in _messages(value)]
    return [str(detail)]


def _first_message(detail) -> str:
    # SimpleJWT puts {"detail": ..., "messages": [...]} inside its token errors.
    if isinstance(detail, dict) and "detail" in detail:
        return str(detail["detail"])
    messages = _messages(detail)
    return messages[0] if messages else ""


def _validation_body(detail) -> dict:
    non_field_keys = {api_settings.NON_FIELD_ERRORS_KEY, "detail"}
    if isinstance(detail, dict):
        field_errors = {key: _messages(value) for key, value in detail.items() if key not in non_field_keys}
        general = _messages([value for key, value in detail.items() if key in non_field_keys])
    else:
        field_errors, general = {}, _messages(detail)
    return {
        "code": "validation_error",
        "message": general[0] if general else VALIDATION_MESSAGE,
        "field_errors": field_errors,
    }


def api_exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = exception_handler(exc, context)
    if response is None:
        return None  # not an API error: Django returns a 500

    if isinstance(exc, exceptions.ValidationError):
        response.data = _validation_body(exc.detail)
    else:
        code = exc.detail.code if isinstance(exc.detail, ErrorDetail) else exc.default_code
        response.data = {"code": code, "message": _first_message(exc.detail)}
    return response
