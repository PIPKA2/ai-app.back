from fastapi import Request
from fastapi.responses import JSONResponse

from ..config.constants import ERROR_MAPPING, INTERNAL_ERROR, VALIDATION_ERROR
from ..types.dataclasses.errors import ErrorSpec


def error_response(*, request: Request, spec: ErrorSpec) -> JSONResponse:
    return JSONResponse(
        status_code=spec.status_code,
        headers={"Cache-Control": "no-store", **dict(spec.headers)},
        content={
            "error": {
                "code": spec.code,
                "message": spec.message,
                "request_id": request.state.request_id,
            }
        },
    )


async def validation_error(request: Request, _exc: Exception) -> JSONResponse:
    return error_response(request=request, spec=VALIDATION_ERROR)


async def identity_error(request: Request, exc: Exception) -> JSONResponse:
    # Resolve by class, including subclasses; never serialize exception details.
    spec = next(
        (ERROR_MAPPING[cls] for cls in type(exc).__mro__ if cls in ERROR_MAPPING),
        INTERNAL_ERROR,
    )
    return error_response(request=request, spec=spec)
