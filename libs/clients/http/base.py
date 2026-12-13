from typing import Any

from httpx import (
    AsyncClient,
    HTTPStatusError,
    RequestError as HTTPXRequestError,
    Response,
    TimeoutException,
)

from ai_errors.http import (
    RequestError,
    RequestTimeoutError,
    ResponseError,
)
from ai_types.enums import HTTPMethod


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
