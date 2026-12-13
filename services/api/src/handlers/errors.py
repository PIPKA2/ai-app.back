from fastapi import Request
from fastapi.responses import JSONResponse


async def validation_error(
    request: Request, _exc: Exception,
) -> JSONResponse:
    # Never echo validation input: it can contain credentials or tokens.
    return JSONResponse(
        status_code=422,
        content={"error": {
            "code": "VALIDATION_ERROR",
            "message": "Invalid request",
            "request_id": request.state.request_id,
        }},
    )
