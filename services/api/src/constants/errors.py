from collections.abc import Mapping
from types import MappingProxyType

from ..errors.identity import (
    APIKeyLimitReached,
    AuthUnavailable,
    IdentityConflict,
    InvalidCredentials,
    InvalidSession,
    PermissionDenied,
    RateLimited,
    ResourceNotFound,
)
from ..types.dataclasses.errors import ErrorSpec
from .auth import AUTH_RATE_WINDOW


INVALID_AUTH = ErrorSpec(
    status_code=401,
    code="INVALID_AUTH",
    message="Invalid credentials or session",
    headers=(("WWW-Authenticate", "Bearer"),),
)
INTERNAL_ERROR = ErrorSpec(status_code=500, code="INTERNAL_ERROR", message="Internal error")
VALIDATION_ERROR = ErrorSpec(status_code=422, code="VALIDATION_ERROR", message="Invalid request")
ERROR_MAPPING: Mapping[type[object], ErrorSpec] = MappingProxyType({
    InvalidCredentials: INVALID_AUTH,
    InvalidSession: INVALID_AUTH,
    IdentityConflict: ErrorSpec(status_code=409, code="IDENTITY_CONFLICT", message="Unable to register account"),
    PermissionDenied: ErrorSpec(status_code=403, code="FORBIDDEN", message="Insufficient permissions"),
    ResourceNotFound: ErrorSpec(status_code=404, code="NOT_FOUND", message="Resource not found"),
    APIKeyLimitReached: ErrorSpec(status_code=409, code="API_KEY_LIMIT", message="API key limit reached"),
    RateLimited: ErrorSpec(status_code=429, code="RATE_LIMITED", message="Too many requests", headers=(("Retry-After", str(AUTH_RATE_WINDOW)),)),
    AuthUnavailable: ErrorSpec(status_code=503, code="AUTH_UNAVAILABLE", message="Authentication unavailable"),
})
