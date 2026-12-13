from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response

from ...config.constants import (
    DEFAULT_SUBSCRIPTION_PAGE_SIZE, MAX_IDEMPOTENCY_KEY_LENGTH, MAX_SUBSCRIPTION_PAGE_SIZE,
)
from .dependencies import AdminDep, SubscriptionReadDep, SubscriptionServiceDep
from .dto import PlanPageResponse, SubscriptionGrantRequest, SubscriptionResponse, SubscriptionRevokeRequest


router = APIRouter(prefix="/v1", tags=["Subscriptions"])
admin_router = APIRouter(prefix="/admin/v1", tags=["Admin Subscriptions"])


@router.get("/subscriptions/plans")
async def plans(service: SubscriptionServiceDep, after: UUID | None = None,
                limit: Annotated[int, Query(ge=1, le=MAX_SUBSCRIPTION_PAGE_SIZE)] = DEFAULT_SUBSCRIPTION_PAGE_SIZE,
                ) -> PlanPageResponse:
    return PlanPageResponse.from_page(await service.plans(after=after, limit=limit))


@router.get("/me/subscription")
async def current(user: SubscriptionReadDep, service: SubscriptionServiceDep,
                  response: Response) -> SubscriptionResponse | None:
    response.headers["Cache-Control"] = "no-store"
    subscription = await service.current(user_id=user.user.id)
    return SubscriptionResponse.from_subscription(subscription) if subscription is not None else None


@admin_router.post("/users/{user_id}/subscriptions/grant")
async def grant(user_id: UUID, body: SubscriptionGrantRequest, actor: AdminDep,
                service: SubscriptionServiceDep, response: Response,
                key: Annotated[str, Header(alias="Idempotency-Key", min_length=1,
                                           max_length=MAX_IDEMPOTENCY_KEY_LENGTH)],
                ) -> SubscriptionResponse:
    response.headers["Cache-Control"] = "no-store"
    subscription = await service.grant(actor=actor, user_id=user_id, plan_id=body.plan_id,
                                       period_end=body.period_end, reason=body.reason, key=key)
    return SubscriptionResponse.from_subscription(subscription)


@admin_router.post("/users/{user_id}/subscriptions/{subscription_id}/revoke")
async def revoke(user_id: UUID, subscription_id: UUID, body: SubscriptionRevokeRequest,
                 actor: AdminDep, service: SubscriptionServiceDep, response: Response,
                 key: Annotated[str, Header(alias="Idempotency-Key", min_length=1,
                                            max_length=MAX_IDEMPOTENCY_KEY_LENGTH)],
                 ) -> SubscriptionResponse:
    response.headers["Cache-Control"] = "no-store"
    subscription = await service.revoke(actor=actor, user_id=user_id, subscription_id=subscription_id,
                                        reason=body.reason, key=key)
    return SubscriptionResponse.from_subscription(subscription)
