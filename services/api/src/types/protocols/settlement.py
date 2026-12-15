from contextlib import AbstractAsyncContextManager
from typing import Protocol

from ..dataclasses.settlement import SettlementCandidate
from ..dataclasses.uow import UnitOfWork


class SettlementRepositoryProtocol(Protocol):
    async def complete(self, *, candidate: SettlementCandidate) -> bool: ...

    async def release(self, *, candidate: SettlementCandidate) -> bool: ...


class SettlementUnitOfWorkProtocol(Protocol):
    async def due(self, *, limit: int) -> tuple[SettlementCandidate, ...]: ...

    def open(
        self,
    ) -> AbstractAsyncContextManager[tuple[UnitOfWork, SettlementRepositoryProtocol]]: ...
