from collections.abc import Mapping
from typing import Protocol
from uuid import UUID

from ai_types.dtos.v1.registry import InstanceLease

from ..dataclasses.authenticated_user import AuthenticatedUser
from ..dtos.support_admin import (
    GenerationQuery,
    QueueObservation,
    ReconciliationRequest,
    ReconciliationResponse,
    SupportPageQuery,
    UserQuery,
)

type SupportRow = Mapping[str, object]


class ReconciliationOperator(Protocol):
    async def resume_polling(
        self, *, actor: AuthenticatedUser, attempt_id: UUID, request: ReconciliationRequest
    ) -> ReconciliationResponse: ...


class SupportReader(Protocol):
    async def providers(self, query: SupportPageQuery) -> list[SupportRow]: ...
    async def users(self, query: UserQuery) -> list[SupportRow]: ...
    async def generations(self, query: GenerationQuery) -> list[SupportRow]: ...
    async def wallet(
        self, user_id: UUID, query: SupportPageQuery
    ) -> tuple[SupportRow, list[SupportRow]] | None: ...


class WorkerReader(Protocol):
    async def observed(self, *, provider: str | None) -> tuple[InstanceLease, ...]: ...


class QueueReader(Protocol):
    async def observed(self, *, provider: str | None) -> list[QueueObservation]: ...
