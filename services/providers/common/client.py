from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ai_errors.http import RequestError, ResponseError
from ai_http.base import BaseHTTPClient
from ai_types.enums import HTTPMethod

from .errors import (
    ProviderOutcomeUnknown, ProviderRateLimited, ProviderRejected,
    ProviderUnauthorized, ProviderUnavailable,
)


ResponseType = TypeVar("ResponseType", bound=BaseModel)


class BaseProviderClient:
    def __init__(self, *, http: BaseHTTPClient) -> None:
        self._http = http

    async def request(
        self, *, method: HTTPMethod, path: str, response_type: type[ResponseType],
        mutating: bool = False, **kwargs: Any,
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
