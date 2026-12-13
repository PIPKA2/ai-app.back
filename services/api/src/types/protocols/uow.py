from contextlib import AbstractAsyncContextManager
from typing import Protocol

from ..dataclasses.uow import UnitOfWork


class UnitOfWorkProtocol(Protocol):
    def open(self) -> AbstractAsyncContextManager[UnitOfWork]: ...
