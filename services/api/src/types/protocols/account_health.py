from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from ..dataclasses.account_health import HealthCandidate, HealthObservation


class AccountHealthRepository(Protocol):
    async def due(self, *, limit: int) -> tuple[HealthCandidate, ...]: ...

    async def record(self, *, candidate: HealthCandidate,
                     observation: HealthObservation) -> bool: ...


class AccountHealthProbe(Protocol):
    async def check(self, *, account_id: UUID, api_key: SecretStr) -> HealthObservation: ...
