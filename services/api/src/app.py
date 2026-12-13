from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from .handlers.errors import validation_error
from .lifespan import ResourceFactory, create_lifespan, open_resources
from .middleware.request_id import request_id_middleware
from .routes.health import internal_router, public_router


def _create_app(*, title: str, resource_factory: ResourceFactory) -> FastAPI:
    app = FastAPI(title=title, version="0.1.0", lifespan=create_lifespan(resource_factory))
    app.middleware("http")(request_id_middleware)
    app.add_exception_handler(RequestValidationError, validation_error)
    return app


def create_gateway(*, resource_factory: ResourceFactory = open_resources) -> FastAPI:
    app = _create_app(title="AI Generation Platform", resource_factory=resource_factory)
    app.include_router(public_router)
    return app


def create_control(*, resource_factory: ResourceFactory = open_resources) -> FastAPI:
    app = _create_app(title="AI Generation Control", resource_factory=resource_factory)
    app.include_router(internal_router)
    return app
