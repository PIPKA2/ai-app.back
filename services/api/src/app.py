from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from .errors.identity import IdentityError
from .errors.billing import BillingError
from .errors.subscriptions import SubscriptionError
from .handlers.errors import identity_error, validation_error
from .routes.auth import router as auth_router
from .config.lifespan import ResourceFactory, ResourceScope, open_resources
from .middleware.request_id import request_id_middleware
from .dependencies.resources import get_resources, get_password_service
from .routes.billing import router as billing_router
from .routes.billing import admin_router as billing_admin_router
from .routes.health import internal_router, public_router
from .routes.subscriptions import router as subscriptions_router
from .routes.subscriptions import admin_router as subscriptions_admin_router


def _create_app(*, title: str, resource_factory: ResourceFactory) -> FastAPI:
    scope = ResourceScope(factory=resource_factory)
    app = FastAPI(title=title, version="0.1.0", lifespan=scope.lifespan)
    app.dependency_overrides[get_resources] = scope.resources
    app.dependency_overrides[get_password_service] = scope.passwords
    app.middleware("http")(request_id_middleware)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(IdentityError, identity_error)
    app.add_exception_handler(BillingError, identity_error)
    app.add_exception_handler(SubscriptionError, identity_error)
    return app


def create_gateway(*, resource_factory: ResourceFactory = open_resources) -> FastAPI:
    app = _create_app(title="AI Generation Platform", resource_factory=resource_factory)
    app.include_router(public_router)
    app.include_router(auth_router)
    app.include_router(billing_router)
    app.include_router(billing_admin_router)
    app.include_router(subscriptions_router)
    app.include_router(subscriptions_admin_router)
    return app


def create_control(*, resource_factory: ResourceFactory = open_resources) -> FastAPI:
    app = _create_app(title="AI Generation Control", resource_factory=resource_factory)
    app.include_router(internal_router)
    return app
