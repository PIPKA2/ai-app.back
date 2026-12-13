from typing import Any, Protocol

import httpx

from ai_errors.http import RequestError, ResponseError


class HTTPClientProtocol(Protocol):
    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response: ...


class BaseHTTPClient:
    def __init__(self, *, client: httpx.AsyncClient) -> None:
        self._client = client

    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        # No automatic retry: a failed POST may have been accepted upstream.
        try:
            response = await self._client.request(method, path, **kwargs)
            response.raise_for_status()
        except httpx.HTTPStatusError as err:
            raise ResponseError(status_code=err.response.status_code) from None
        except httpx.RequestError:
            raise RequestError("Upstream transport failure") from None
        return response
