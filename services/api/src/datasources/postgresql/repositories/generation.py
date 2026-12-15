from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from ....config.constants import (
    CATALOG_MAX_ROUTES,
    DEFAULT_GENERATION_DAILY_CREDITS,
    DEFAULT_GENERATION_PENDING_LIMIT,
)
from ....errors.generation import GenerationLimitReached, GenerationUnavailable
from ....types.dataclasses.generation import (
    CatalogRoute,
    GenerationCursor,
    GenerationQuote,
    GenerationRecord,
    GenerationRequest,
)
from ....types.enums.generation import GenerationStatus
from .. import queries


class GenerationRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def catalog(
        self,
        *,
        at: datetime,
        model: str | None = None,
        operation: str | None = None,
        provider: str | None = None,
    ) -> tuple[CatalogRoute, ...]:
        rows = (
            (
                await self._session.execute(
                    queries.GENERATION_CATALOG,
                    {
                        "at": at,
                        "model": model,
                        "operation": operation,
                        "provider": provider,
                        "limit": CATALOG_MAX_ROUTES + 1,
                    },
                )
            )
            .mappings()
            .all()
        )
        if len(rows) > CATALOG_MAX_ROUTES:
            raise GenerationUnavailable()
        return tuple(CatalogRoute(**dict(row)) for row in rows)

    async def by_key(self, *, user_id: UUID, key: str) -> GenerationRecord | None:
        row = (
            (
                await self._session.execute(
                    queries.GENERATION_BY_KEY, {"user_id": user_id, "key": key}
                )
            )
            .mappings()
            .one_or_none()
        )
        return self._record(row) if row is not None else None

    async def get(self, *, user_id: UUID, generation_id: UUID) -> GenerationRecord | None:
        row = (
            (
                await self._session.execute(
                    queries.GENERATION_BY_ID, {"user_id": user_id, "id": generation_id}
                )
            )
            .mappings()
            .one_or_none()
        )
        return self._record(row) if row is not None else None

    @staticmethod
    def _record(row: RowMapping) -> GenerationRecord:
        return GenerationRecord(
            **{
                **dict(row),
                "status": GenerationStatus(row["status"]),
                "request_hash": bytes(row["request_hash"]),
            }
        )

    async def history(
        self, *, user_id: UUID, cursor: GenerationCursor | None, limit: int
    ) -> tuple[GenerationRecord, ...]:
        rows = (
            (
                await self._session.execute(
                    queries.GENERATION_HISTORY,
                    {
                        "user_id": user_id,
                        "before_at": cursor.created_at if cursor else None,
                        "before_id": cursor.id if cursor else None,
                        "limit": limit,
                    },
                )
            )
            .mappings()
            .all()
        )
        return tuple(self._record(row) for row in rows)

    async def check_limits(self, *, user_id: UUID, credits: int, at: datetime) -> None:
        # Called under the wallet row lock; UTC day, counts all admitted prices
        # (including released holds) to bound abuse and retry storms.
        limits = (
            (await self._session.execute(queries.GENERATION_LIMITS, {"user_id": user_id}))
            .mappings()
            .one_or_none()
        )
        pending = limits["max_pending_generations"] if limits else DEFAULT_GENERATION_PENDING_LIMIT
        daily = limits["daily_credit_limit"] if limits else DEFAULT_GENERATION_DAILY_CREDITS
        usage = (
            (
                await self._session.execute(
                    queries.GENERATION_USAGE,
                    {
                        "user_id": user_id,
                        "day_start": at.replace(hour=0, minute=0, second=0, microsecond=0),
                    },
                )
            )
            .mappings()
            .one()
        )
        if usage["pending"] >= pending or usage["daily"] + credits > daily:
            raise GenerationLimitReached()

    async def create(
        self,
        *,
        record: GenerationRecord,
        request: GenerationRequest,
        quote: GenerationQuote,
        key: str,
    ) -> None:
        await self._session.execute(
            queries.INSERT_GENERATION,
            {
                "id": record.id,
                "user_id": record.user_id,
                "model_id": record.model_id,
                "operation": record.operation,
                "requested_provider_id": record.requested_provider_id,
                "payload": request.payload,
                "request_hash": record.request_hash,
                "key": key,
                "price_rule_id": record.price_rule_id,
                "credits": record.quoted_price,
                "price_snapshot": {
                    "version": quote.price_version,
                    "credits": quote.credits,
                    "routes": [
                        {"id": str(route.id), "manifest_digest": route.manifest_digest}
                        for route in quote.routes
                    ],
                },
                "at": record.created_at,
                "deadline_at": record.deadline_at,
            },
        )

    async def created_event(self, record: GenerationRecord) -> None:
        event_id = uuid4()
        payload = {
            "event_id": str(event_id),
            "schema_version": 1,
            "generation_id": str(record.id),
            "model_id": str(record.model_id),
            "operation": record.operation,
            "status": record.status.value,
            "state_version": 0,
        }
        params = {"id": event_id, "generation_id": record.id, "payload": payload}
        await self._session.execute(queries.INSERT_GENERATION_CREATED_EVENT, params)
        await self._session.execute(queries.INSERT_GENERATION_CREATED_OUTBOX, params)
