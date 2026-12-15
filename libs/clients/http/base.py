from asyncio import timeout
from re import fullmatch
from typing import Any

from ai_errors.http import (
    RequestError,
    RequestTimeoutError,
    ResponseError,
)
from ai_types.enums import HTTPMethod
from httpx import (
    AsyncClient,
    HTTPStatusError,
    Response,
    TimeoutException,
)
from httpx import RequestError as HTTPXRequestError


class BaseHTTPClient:
    def __init__(
        self,
        *,
        client: AsyncClient,
    ) -> None:
        self._client = client

    async def request(
        self,
        method: HTTPMethod | str,
        path: str,
        **kwargs: Any,
    ) -> Response:
        # A transport timeout is not evidence that upstream rejected a submit.
        try:
            response = await self._client.request(
                method,
                path,
                **kwargs,
            )
            response.raise_for_status()
        except TimeoutException:
            raise RequestTimeoutError("Upstream request timed out") from None
        except HTTPStatusError as err:
            raise ResponseError(status_code=err.response.status_code) from None
        except HTTPXRequestError:
            raise RequestError("Upstream transport failure") from None

        return response

    async def download(
        self,
        *,
        path: str,
        headers: dict[str, str],
        max_bytes: int,
        content_types: frozenset[str],
        timeout_seconds: float,
    ) -> tuple[bytes, str]:
        """Bounded read from the configured origin, never a remote-supplied URL."""
        if (
            not fullmatch(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", path)
            or not self._client.base_url.host
            or self._client.base_url.scheme not in ("http", "https")
            or not 1 <= max_bytes <= 64 * 1024 * 1024
            or timeout_seconds <= 0
        ):
            raise RequestError("Invalid media request")
        try:
            async with timeout(timeout_seconds):
                async with self._client.stream(
                    "GET",
                    path,
                    headers={**headers, "Accept-Encoding": "identity"},
                    follow_redirects=False,
                ) as response:
                    if response.status_code != 200:
                        raise ResponseError(status_code=response.status_code)
                    content_type = (
                        response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    )
                    if (
                        content_type not in content_types
                        or response.headers.get("content-encoding", "identity").lower()
                        != "identity"
                        or "content-range" in response.headers
                    ):
                        raise RequestError("Invalid media response")
                    declared = response.headers.get("content-length")
                    if declared is not None and (
                        not declared.isascii()
                        or not declared.isdecimal()
                        or len(declared) > 10
                        or not 1 <= int(declared) <= max_bytes
                    ):
                        raise RequestError("Invalid media length")
                    data = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                        if len(data) + len(chunk) > max_bytes:
                            raise RequestError("Media exceeds size limit")
                        data.extend(chunk)
                    if not data or (declared is not None and len(data) != int(declared)):
                        raise RequestError("Invalid media length")
                    return bytes(data), content_type
        except (TimeoutException, TimeoutError):
            raise RequestTimeoutError("Media download timed out") from None
        except HTTPXRequestError:
            raise RequestError("Media transport failure") from None
