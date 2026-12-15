from collections.abc import Callable, Coroutine, Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request, Response
from starlette.middleware import Middleware

from ..dependencies.resources import get_password_service, get_resources
from ..types.dataclasses.application import ApplicationConfig
from .lifespan import ResourceFactory, ResourceScope


class ApplicationFactory:
    """Shared wiring; each created application owns its own resource scope."""

    def __init__(
        self,
        *,
        middleware: Sequence[Middleware],
        exception_handlers: Mapping[
            type[Exception], Callable[[Request, Exception], Coroutine[Any, Any, Response]]
        ],
    ) -> None:
        self._middleware = tuple(middleware)
        self._exception_handlers: dict[
            int | type[Exception], Callable[[Request, Any], Coroutine[Any, Any, Response]]
        ] = {key: handler for key, handler in exception_handlers.items()}

    def create(
        self,
        *,
        config: ApplicationConfig,
        resource_factory: ResourceFactory,
    ) -> FastAPI:
        scope = ResourceScope(factory=resource_factory)
        app = FastAPI(
            title=config.title,
            version=config.version,
            lifespan=scope.lifespan,
            middleware=list(self._middleware),
            exception_handlers=dict(self._exception_handlers),
        )
        app.dependency_overrides.update(
            {
                get_resources: scope.resources,
                get_password_service: scope.passwords,
            }
        )
        for router in config.routers:
            app.include_router(router)
        return app
