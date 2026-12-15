from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ValidationError

from ..errors.identity import PermissionDenied, ResourceNotFound
from ..errors.support_admin import SupportReadUnavailable
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dtos.support_admin import (
    GenerationQuery,
    QueueObservations,
    QueueQuery,
    ReconciliationRequest,
    ReconciliationResponse,
    SupportCursor,
    SupportGeneration,
    SupportLedgerEntry,
    SupportPage,
    SupportPageQuery,
    SupportProvider,
    SupportUser,
    SupportWallet,
    UserQuery,
    WorkerObservation,
    WorkerObservations,
    WorkerQuery,
)
from ..types.protocols.support_admin import (
    QueueReader,
    ReconciliationOperator,
    SupportReader,
    SupportRow,
    WorkerReader,
)


def page[T: BaseModel](
    rows: list[SupportRow], *, limit: int, model: type[T]
) -> SupportPage[T]:
    try:
        items = [model.model_validate(row) for row in rows[:limit]]
        cursor = SupportCursor.model_validate({
            "created_at": rows[limit - 1]["created_at"], "id": rows[limit - 1]["id"]
        }) if len(rows) > limit else None
        return SupportPage(items=items, next_cursor=cursor)
    except (ValidationError, KeyError):
        raise SupportReadUnavailable() from None


class SupportService:
    def __init__(
        self, *, reader: SupportReader, workers: WorkerReader | None = None,
        reconciliation: ReconciliationOperator | None = None,
        queues: QueueReader | None = None,
    ) -> None:
        self._reader = reader
        self._workers = workers
        self._reconciliation = reconciliation
        self._queues = queues

    async def queues(
        self, *, actor: AuthenticatedUser, query: QueueQuery
    ) -> QueueObservations:
        if actor.user.role != "admin":
            raise PermissionDenied()
        if self._queues is None:
            raise SupportReadUnavailable()
        at = datetime.now(UTC)
        return QueueObservations(
            observed_at=at, items=await self._queues.observed(provider=query.provider)
        )

    async def reconcile(
        self, *, actor: AuthenticatedUser, attempt_id: UUID, request: ReconciliationRequest
    ) -> ReconciliationResponse:
        if actor.user.role != "admin" or actor.user.status != "active":
            raise PermissionDenied()
        if self._reconciliation is None:
            raise SupportReadUnavailable()
        return await self._reconciliation.resume_polling(
            actor=actor, attempt_id=attempt_id, request=request
        )

    async def providers(
        self, *, actor: AuthenticatedUser, query: SupportPageQuery
    ) -> SupportPage[SupportProvider]:
        if actor.user.role != "admin":
            raise PermissionDenied()
        return page(await self._reader.providers(query), limit=query.limit, model=SupportProvider)

    async def workers(
        self, *, actor: AuthenticatedUser, query: WorkerQuery
    ) -> WorkerObservations:
        if actor.user.role != "admin":
            raise PermissionDenied()
        if self._workers is None:
            raise SupportReadUnavailable()
        sampled_at = datetime.now(UTC)
        leases = await self._workers.observed(provider=query.provider)
        return WorkerObservations(
            observed_at=sampled_at,
            items=[WorkerObservation.model_validate(lease.model_dump()) for lease in leases],
        )

    async def users(
        self, *, actor: AuthenticatedUser, query: UserQuery
    ) -> SupportPage[SupportUser]:
        if actor.user.role != "admin":
            raise PermissionDenied()
        return page(await self._reader.users(query), limit=query.limit, model=SupportUser)

    async def generations(
        self, *, actor: AuthenticatedUser, query: GenerationQuery
    ) -> SupportPage[SupportGeneration]:
        if actor.user.role not in {"admin", "support"}:
            raise PermissionDenied()
        return page(
            await self._reader.generations(query), limit=query.limit, model=SupportGeneration
        )

    async def wallet(
        self, *, actor: AuthenticatedUser, user_id: UUID, query: SupportPageQuery
    ) -> SupportWallet:
        if actor.user.role != "admin":
            raise PermissionDenied()
        result = await self._reader.wallet(user_id, query)
        if result is None:
            raise ResourceNotFound()
        wallet, entries = result
        try:
            return SupportWallet.model_validate({
                **wallet, "ledger": page(entries, limit=query.limit, model=SupportLedgerEntry)
            })
        except ValidationError:
            raise SupportReadUnavailable() from None
