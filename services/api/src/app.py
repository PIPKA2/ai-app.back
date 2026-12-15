from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware

from .config.application import ApplicationFactory
from .config.lifespan import ResourceFactory, open_control_resources, open_resources
from .errors.analytics import AnalyticsError
from .errors.attempt_claims import AttemptClaimError
from .errors.billing import BillingError
from .errors.catalog_admin import CatalogAdminError
from .errors.credential_broker import CredentialBrokerError
from .errors.generation import GenerationError
from .errors.identity import IdentityError
from .errors.provider_accounts import ProviderAccountError
from .errors.registry import RegistryError
from .errors.service_auth import ServiceAuthError
from .errors.subscriptions import SubscriptionError
from .errors.support_admin import SupportAdminError
from .handlers.errors import identity_error, validation_error
from .middleware.request_id import request_id_middleware
from .routes.analytics_admin import router as analytics_admin_router
from .routes.assets import router as assets_router
from .routes.attempts import router as attempts_router
from .routes.auth import router as auth_router
from .routes.billing import admin_router as billing_admin_router
from .routes.billing import router as billing_router
from .routes.catalog_admin import router as catalog_admin_router
from .routes.generations import router as generations_router
from .routes.health import internal_router, public_router
from .routes.provider_admin import router as provider_admin_router
from .routes.registry import router as registry_router
from .routes.service_admin import router as service_admin_router
from .routes.service_auth import router as service_auth_router
from .routes.subscriptions import admin_router as subscriptions_admin_router
from .routes.subscriptions import router as subscriptions_router
from .routes.support_admin import router as support_admin_router
from .types.dataclasses.application import ApplicationConfig

_FACTORY = ApplicationFactory(
    middleware=(Middleware(BaseHTTPMiddleware, dispatch=request_id_middleware),),
    exception_handlers={
        RequestValidationError: validation_error,
        IdentityError: identity_error,
        AnalyticsError: identity_error,
        SupportAdminError: identity_error,
        AttemptClaimError: identity_error,
        CredentialBrokerError: identity_error,
        BillingError: identity_error,
        CatalogAdminError: identity_error,
        GenerationError: identity_error,
        SubscriptionError: identity_error,
        RegistryError: identity_error,
        ProviderAccountError: identity_error,
        ServiceAuthError: identity_error,
    },
)

_GATEWAY = ApplicationConfig(
    title="AI Generation Platform",
    routers=(
        public_router,
        auth_router,
        billing_router,
        billing_admin_router,
        subscriptions_router,
        subscriptions_admin_router,
        service_admin_router,
        provider_admin_router,
        generations_router,
        assets_router,
        catalog_admin_router,
        analytics_admin_router,
        support_admin_router,
    ),
)

_CONTROL = ApplicationConfig(
    title="AI Generation Control",
    routers=(internal_router, service_auth_router, registry_router, attempts_router),
)


def create_gateway(*, resource_factory: ResourceFactory = open_resources) -> FastAPI:
    return _FACTORY.create(config=_GATEWAY, resource_factory=resource_factory)


def create_control(*, resource_factory: ResourceFactory = open_control_resources) -> FastAPI:
    return _FACTORY.create(config=_CONTROL, resource_factory=resource_factory)
