from datetime import UTC

import httpx
import pytest
from ai_config.options import (
    HTTPLimitsOptions,
    HTTPOptions,
    HTTPTimeoutOptions,
    RedisOptions,
)
from ai_errors.http import RequestError, RequestTimeoutError
from ai_http import BaseHTTPClient, HTTPConnection
from ai_tools.time import now
from ai_types.enums import HTTPMethod
from pydantic import ValidationError


def test_nested_options() -> None:
    options = HTTPOptions(
        base_url="https://example.test",
        timeout=HTTPTimeoutOptions(connect=1.5),
    )
    assert options.timeout.connect == 1.5
    with pytest.raises(ValidationError):
        HTTPLimitsOptions(max_connections=2, max_keepalive_connections=3)
    with pytest.raises(ValidationError):
        HTTPTimeoutOptions(pool=0)
    with pytest.raises(ValidationError):
        RedisOptions(host="redis", password="")
    assert "fixture-secret" not in repr(RedisOptions(host="redis", password="fixture-secret"))
    assert now().tzinfo == UTC


@pytest.mark.asyncio
async def test_cached_http_client_lifecycle() -> None:
    connection = HTTPConnection(options=HTTPOptions(base_url="https://example.test"))
    assert "client" not in connection.__dict__
    await connection.aclose()
    async with connection.open() as client:
        assert connection.client is client
        assert not client.is_closed
        assert not client.follow_redirects
    assert client.is_closed
    await connection.aclose()


@pytest.mark.asyncio
async def test_timeout_classification_and_response() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/timeout":
            raise httpx.ReadTimeout("fixture-secret", request=request)
        if request.url.path == "/error":
            raise httpx.ConnectError("fixture-secret", request=request)
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond),
        base_url="https://example.test",
    ) as transport:
        client = BaseHTTPClient(client=transport)
        response = await client.request(HTTPMethod.GET, "/ok")
        assert response.json() == {"ok": True}
        with pytest.raises(RequestTimeoutError) as timeout:
            await client.request(HTTPMethod.POST, "/timeout")
        with pytest.raises(RequestError) as error:
            await client.request(HTTPMethod.POST, "/error")
        assert not isinstance(error.value, RequestTimeoutError)
        assert "fixture-secret" not in str(timeout.value)
        assert "fixture-secret" not in str(error.value)
