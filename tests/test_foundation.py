import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ai_contracts.v1.messages import SubmitPayload
from ai_http.client import BaseHTTPClient
from ai_http.exceptions import ResponseError
from platform_core.api.dependencies.health import ProcessInfo, gateway_info
from platform_core.bootstrap.apps import create_control, create_gateway
from platform_core.modules.billing.domain.wallet import InsufficientCredits, WalletBalance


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
        SubmitPayload.model_validate({
            "operation": "text-to-video", "external_model_id": "demo",
            "input_ref": "ref", "access_token": "test-only",
        })


def test_api_dependencies() -> None:
    app = create_gateway()
    app.dependency_overrides[gateway_info] = lambda: ProcessInfo(name="override")
    with TestClient(app) as client:
        assert client.get("/health/live").json()["service"] == "override"
    with TestClient(create_control()) as client:
        assert client.get("/health/live").json()["service"] == "control-api"


@pytest.mark.asyncio
async def test_http_no_retry_and_safe_error() -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="test-secret", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond),
                                 base_url="https://example.test") as transport:
        client = BaseHTTPClient(client=transport)
        with pytest.raises(ResponseError) as error:
            await client.request("POST", "/submit")
        assert error.value.status_code == 503
        assert "test-secret" not in str(error.value)
        assert calls == 1
