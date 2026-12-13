from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, cast

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware

from ai_api.config.application import ApplicationFactory
from ai_api.dependencies.resources import get_resources
from ai_api.errors.identity import IdentityError, InvalidSession
from ai_api.handlers.errors import identity_error
from ai_api.middleware.request_id import request_id_middleware
from ai_api.types.dataclasses.application import ApplicationConfig
from ai_api.types.dataclasses.resources import Resources


def test_factory_isolates_routes_dependencies_and_lifespan() -> None:
    events: list[str] = []

    def resources(name: str):
        @asynccontextmanager
        async def open_resources() -> AsyncIterator[Resources]:
            events.append(f"open:{name}")
            try:
                yield cast(Resources, name)
            finally:
                events.append(f"close:{name}")
        return open_resources

    gateway = APIRouter()
    control = APIRouter()

    @gateway.get("/gateway")
    async def gateway_route(value: Annotated[Resources, Depends(get_resources)]) -> str:
        return cast(str, value)

    @control.get("/control")
    async def control_route(value: Annotated[Resources, Depends(get_resources)]) -> str:
        return cast(str, value)

    @gateway.get("/error")
    async def error_route() -> None:
        raise InvalidSession()

    factory = ApplicationFactory(
        middleware=(Middleware(BaseHTTPMiddleware, dispatch=request_id_middleware),),
        exception_handlers={IdentityError: identity_error},
    )
    first = factory.create(config=ApplicationConfig(title="Gateway", routers=(gateway,)),
                           resource_factory=resources("one"))
    second = factory.create(config=ApplicationConfig(title="Control", routers=(control,)),
                            resource_factory=resources("two"))
    with TestClient(first) as one, TestClient(second) as two:
        assert one.get("/gateway").json() == "one"
        assert two.get("/control").json() == "two"
        assert one.get("/control").status_code == 404
        assert two.get("/gateway").status_code == 404
        response = one.get("/error")
        assert response.status_code == 401
        assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
        assert not hasattr(first.state, "resources")
        assert not hasattr(second.state, "resources")
    assert events == ["open:one", "open:two", "close:two", "close:one"]
