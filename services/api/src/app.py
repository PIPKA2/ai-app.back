from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from .handlers.errors import validation_error
from .middleware.request_id import request_id_middleware
from .routes.health import internal_router, public_router


def _create_app(*, title: str) -> FastAPI:
    app = FastAPI(title=title, version="0.1.0")
    app.middleware("http")(request_id_middleware)
    app.add_exception_handler(RequestValidationError, validation_error)
    return app


def create_gateway() -> FastAPI:
    app = _create_app(title="AI Generation Platform")
    app.include_router(public_router)
    return app


def create_control() -> FastAPI:
    app = _create_app(title="AI Generation Control")
    app.include_router(internal_router)
    return app
