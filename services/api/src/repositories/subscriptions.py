from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.subscriptions import Subscription, SubscriptionStatus
from ..models.subscriptions import UserSubscriptionModel


class SubscriptionRepositoryProtocol(Protocol):
    async def current(self, user_id: UUID) -> Subscription | None: ...


class SubscriptionRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def current(self, user_id: UUID) -> Subscription | None:
        stmt = select(UserSubscriptionModel).where(
            UserSubscriptionModel.user_id == user_id,
            UserSubscriptionModel.status.in_(("trialing", "active", "past_due")),
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return Subscription(
            id=row.id, user_id=row.user_id, plan_id=row.plan_id,
            status=SubscriptionStatus(row.status), period_start=row.period_start,
            period_end=row.period_end, cancel_at_period_end=row.cancel_at_period_end,
            version=row.version,
        )
