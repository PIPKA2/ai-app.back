from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

import httpx
import pytest
from ai_api.app import create_control, create_gateway
from ai_api.dependencies.resources import gateway_info
from ai_api.types.dataclasses.process import ProcessInfo
from ai_api.types.dataclasses.resources import Resources
from ai_errors.http import ResponseError
from ai_http.client import BaseHTTPClient
from ai_types.dtos.v1.messages import SubmitPayload
from fastapi.testclient import TestClient
from pydantic import ValidationError


@asynccontextmanager
async def no_resources() -> AsyncIterator[Resources]:
    # Existing liveness and error-handler tests never access resources.
    yield cast(Resources, object())


from ai_api.errors.billing import InsufficientCredits
from ai_api.types.dataclasses.wallet import WalletBalance


def test_wallet() -> None:
    held = WalletBalance(100).reserve(30)
    assert held == WalletBalance(70, 30)
    assert held.capture(30) == WalletBalance(70, 0)
    assert held.release(30) == WalletBalance(100, 0)
    with pytest.raises(InsufficientCredits):
        held.reserve(71)
    with pytest.raises(ValueError):
        held.capture(31)


def test_contract_rejects_extra_secret() -> None:
    with pytest.raises(ValidationError):
        SubmitPayload.model_validate(
            {
                "operation": "text-to-video",
                "external_model_id": "demo",
                "payload": {"prompt": "ref"},
                "access_token": "test-only",
            }
        )


def test_api_dependencies() -> None:
    app = create_gateway(resource_factory=no_resources)
    app.dependency_overrides[gateway_info] = lambda: ProcessInfo(name="override")
    with TestClient(app) as client:
        assert client.get("/health/live").json()["service"] == "override"
    with TestClient(create_control(resource_factory=no_resources)) as client:
        assert client.get("/health/live").json()["service"] == "control-api"


@pytest.mark.asyncio
async def test_http_no_retry_and_safe_error() -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="test-secret", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), base_url="https://example.test"
    ) as transport:
        client = BaseHTTPClient(client=transport)
        with pytest.raises(ResponseError) as error:
            await client.request("POST", "/submit")
        assert error.value.status_code == 503
        assert "test-secret" not in str(error.value)
        assert calls == 1


def test_validation_error_does_not_echo_input() -> None:
    app = create_gateway(resource_factory=no_resources)

    @app.get("/test")
    async def probe(number: int) -> dict[str, int]:
        return {"number": number}

    with TestClient(app) as client:
        response = client.get("/test", params={"number": "secret-fixture"})
        assert response.status_code == 422
        assert "secret-fixture" not in response.text
        assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
