from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import cached_property

from httpx import (
    AsyncClient,
    Limits,
    Timeout,
)

from ai_config.options import HTTPOptions


class HTTPConnection:
    def __init__(
        self,
        *,
        options: HTTPOptions,
    ) -> None:
        self._options = options

    @cached_property
    def client(self) -> AsyncClient:
        options = self._options

        return AsyncClient(
            base_url=str(options.base_url),
            timeout=Timeout(**options.timeout.model_dump()),
            limits=Limits(**options.limits.model_dump()),
            follow_redirects=False,
            trust_env=False,
        )

    async def aclose(self) -> None:
        if "client" in self.__dict__:
            await self.client.aclose()

    @asynccontextmanager
    async def open(self) -> AsyncIterator[AsyncClient]:
        try:
            yield self.client
        finally:
            await self.aclose()
