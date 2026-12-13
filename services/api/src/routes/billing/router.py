from fastapi import APIRouter, Response

from ..auth.dependencies import BillingReadDep
from .dependencies import BillingServiceDep
from .dto import BalanceResponse


router = APIRouter(prefix="/v1", tags=["Billing"])


@router.get("/me/balance")
async def balance(
    user: BillingReadDep,
    service: BillingServiceDep,
    response: Response,
) -> BalanceResponse:
    wallet = await service.balance(user_id=user.user.id)
    response.headers["Cache-Control"] = "no-store"
    return BalanceResponse.from_snapshot(wallet)
