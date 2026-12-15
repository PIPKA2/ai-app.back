from typing import Any, TypeVar

from ai_errors.http import RequestError, ResponseError
from ai_http.base import BaseHTTPClient
from ai_types.enums import HTTPMethod
from pydantic import BaseModel, ValidationError

from .constants import MEDIA_CONTENT_TYPES, MEDIA_DOWNLOAD_TIMEOUT, MEDIA_MAX_BYTES
from .errors import (
    ProviderOutcomeUnknown,
    ProviderRateLimited,
    ProviderRejected,
    ProviderUnauthorized,
    ProviderUnavailable,
)

ResponseType = TypeVar("ResponseType", bound=BaseModel)


class BaseProviderClient:
    def __init__(self, *, http: BaseHTTPClient) -> None:
        self._http = http

    async def request(
        self,
        *,
        method: HTTPMethod,
        path: str,
        response_type: type[ResponseType],
        mutating: bool = False,
        **kwargs: Any,
    ) -> ResponseType:
        try:
            response = await self._http.request(method, path, **kwargs)
        except RequestError:
            raise (ProviderOutcomeUnknown() if mutating else ProviderUnavailable()) from None
        except ResponseError as exc:
            # A 5xx or unclassified response is not proof that a write was rejected.
            if exc.status_code in (401, 403):
                raise ProviderUnauthorized() from None
            if exc.status_code == 429:
                raise ProviderRateLimited() from None
            if exc.status_code in (400, 404, 409, 422):
                raise ProviderRejected() from None
            raise (ProviderOutcomeUnknown() if mutating else ProviderUnavailable()) from None
        try:
            return response_type.model_validate_json(response.content)
        except (ValidationError, ValueError):
            raise (ProviderOutcomeUnknown() if mutating else ProviderUnavailable()) from None

    async def download_media(
        self, *, path: str, headers: dict[str, str], max_bytes: int = MEDIA_MAX_BYTES
    ) -> tuple[bytes, str]:
        try:
            return await self._http.download(
                path=path,
                headers=headers,
                max_bytes=max_bytes,
                content_types=MEDIA_CONTENT_TYPES,
                timeout_seconds=MEDIA_DOWNLOAD_TIMEOUT,
            )
        except RequestError:
            raise ProviderUnavailable() from None
        except ResponseError as exc:
            if exc.status_code in (401, 403):
                raise ProviderUnauthorized() from None
            if exc.status_code == 429:
                raise ProviderRateLimited() from None
            if exc.status_code in (400, 404, 409, 422):
                raise ProviderRejected() from None
            raise ProviderUnavailable() from None
