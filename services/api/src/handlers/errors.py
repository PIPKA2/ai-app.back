from fastapi import Request
from fastapi.responses import JSONResponse

from ..domain.identity.errors import (
    AuthUnavailable,
    IdentityConflict,
    InvalidCredentials,
    InvalidSession,
    RateLimited,
)


async def validation_error(
    request: Request, _exc: Exception,
) -> JSONResponse:
    # Never echo validation input: it can contain credentials or tokens.
    return JSONResponse(
        status_code=422,
        headers={"Cache-Control": "no-store"},
        content={"error": {
            "code": "VALIDATION_ERROR",
            "message": "Invalid request",
            "request_id": request.state.request_id,
        }},
    )


async def identity_error(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, (InvalidCredentials, InvalidSession)):
        status_code, code, message = 401, "INVALID_AUTH", "Invalid credentials or session"
    elif isinstance(exc, IdentityConflict):
        status_code, code, message = 409, "IDENTITY_CONFLICT", "Unable to register account"
    elif isinstance(exc, RateLimited):
        status_code, code, message = 429, "RATE_LIMITED", "Too many requests"
    elif isinstance(exc, AuthUnavailable):
        status_code, code, message = 503, "AUTH_UNAVAILABLE", "Authentication unavailable"
    else:
        status_code, code, message = 500, "INTERNAL_ERROR", "Internal error"
    headers = {"Cache-Control": "no-store"}
    if status_code == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if status_code == 429:
        headers["Retry-After"] = "60"
    return JSONResponse(status_code=status_code, headers=headers, content={"error": {
        "code": code, "message": message, "request_id": request.state.request_id,
    }})
