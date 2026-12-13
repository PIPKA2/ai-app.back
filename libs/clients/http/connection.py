from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from .options import HTTPOptions


class HTTPConnection:
    def __init__(self, *, options: HTTPOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator[httpx.AsyncClient]:
        options = self._options
        async with httpx.AsyncClient(
            base_url=options.base_url,
            timeout=httpx.Timeout(
                connect=options.connect_timeout,
                read=options.read_timeout,
                write=options.write_timeout,
                pool=options.pool_timeout,
            ),
            limits=httpx.Limits(
                max_connections=options.max_connections,
                max_keepalive_connections=options.max_keepalive_connections,
            ),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            yield client
