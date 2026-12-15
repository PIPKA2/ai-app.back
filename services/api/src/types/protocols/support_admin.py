from collections.abc import Mapping
from typing import Protocol
from uuid import UUID

from ai_types.dtos.v1.registry import InstanceLease

from ..dtos.support_admin import GenerationQuery, SupportPageQuery, UserQuery

type SupportRow = Mapping[str, object]


class SupportReader(Protocol):
    async def providers(self, query: SupportPageQuery) -> list[SupportRow]: ...
    async def users(self, query: UserQuery) -> list[SupportRow]: ...
    async def generations(self, query: GenerationQuery) -> list[SupportRow]: ...
    async def wallet(
        self, user_id: UUID, query: SupportPageQuery
    ) -> tuple[SupportRow, list[SupportRow]] | None: ...


class WorkerReader(Protocol):
    async def observed(self, *, provider: str | None) -> tuple[InstanceLease, ...]: ...
