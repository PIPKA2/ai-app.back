from datetime import datetime
from typing import Protocol
from uuid import UUID

from ..dataclasses.generation import (
    CatalogRoute,
    GenerationCursor,
    GenerationQuote,
    GenerationRecord,
    GenerationRequest,
)


class GenerationRepositoryProtocol(Protocol):
    async def catalog(
        self,
        *,
        at: datetime,
        model: str | None = None,
        operation: str | None = None,
        provider: str | None = None,
    ) -> tuple[CatalogRoute, ...]: ...
    async def by_key(self, *, user_id: UUID, key: str) -> GenerationRecord | None: ...
    async def get(self, *, user_id: UUID, generation_id: UUID) -> GenerationRecord | None: ...
    async def history(
        self, *, user_id: UUID, cursor: GenerationCursor | None, limit: int
    ) -> tuple[GenerationRecord, ...]: ...
    async def check_limits(self, *, user_id: UUID, credits: int, at: datetime) -> None: ...
    async def create(
        self,
        *,
        record: GenerationRecord,
        request: GenerationRequest,
        quote: GenerationQuote,
        key: str,
    ) -> None: ...
    async def created_event(self, record: GenerationRecord) -> None: ...
