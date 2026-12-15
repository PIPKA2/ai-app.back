from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response

from ...config.constants import (
    DEFAULT_LEDGER_PAGE_SIZE,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    MAX_LEDGER_PAGE_SIZE,
)
from ...errors.billing import InvalidBillingOperation
from ...types.dataclasses.billing import LedgerCursor
from .dependencies import BillingAdminDep, BillingReadDep, BillingServiceDep
from .dto import AdjustmentRequest, BalanceResponse, TransactionPageResponse, TransactionResponse

router = APIRouter(prefix="/v1", tags=["Billing"])
admin_router = APIRouter(prefix="/admin/v1", tags=["Admin Billing"])


@router.get("/me/balance")
async def balance(
    user: BillingReadDep,
    service: BillingServiceDep,
    response: Response,
) -> BalanceResponse:
    wallet = await service.balance(user_id=user.user.id)
    response.headers["Cache-Control"] = "no-store"
    return BalanceResponse.from_snapshot(wallet)


@router.get("/me/transactions")
async def transactions(
    user: BillingReadDep,
    service: BillingServiceDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=MAX_LEDGER_PAGE_SIZE)] = DEFAULT_LEDGER_PAGE_SIZE,
    before_at: Annotated[datetime | None, Query()] = None,
    before_id: Annotated[UUID | None, Query()] = None,
) -> TransactionPageResponse:
    if (before_at is None) != (before_id is None):
        raise InvalidBillingOperation()
    cursor = (
        LedgerCursor(created_at=before_at, id=before_id)
        if before_at is not None and before_id is not None
        else None
    )
    page = await service.history(user_id=user.user.id, cursor=cursor, limit=limit)
    response.headers["Cache-Control"] = "no-store"
    return TransactionPageResponse.from_page(page)


@admin_router.post("/users/{user_id}/adjustments")
async def adjustment(
    user_id: UUID,
    body: AdjustmentRequest,
    actor: BillingAdminDep,
    service: BillingServiceDep,
    response: Response,
    key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=1, max_length=MAX_IDEMPOTENCY_KEY_LENGTH)
    ],
) -> TransactionResponse:
    entry = await service.adjust(
        actor=actor,
        user_id=user_id,
        amount=body.amount,
        reason=body.reason,
        key=key,
    )
    response.headers["Cache-Control"] = "no-store"
    return TransactionResponse.from_entry(entry)
