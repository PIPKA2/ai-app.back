from typing import (
    Any,
    Protocol,
    TypeVar,
)

from ..enums import HTTPMethod


ResponseT = TypeVar("ResponseT", covariant=True)


class HTTPClientProtocol(Protocol[ResponseT]):
    async def request(
        self,
        method: HTTPMethod | str,
        path: str,
        **kwargs: Any,
    ) -> ResponseT: ...
