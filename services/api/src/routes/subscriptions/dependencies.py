from typing import Annotated

from fastapi import Depends

from ...dependencies.database import UnitOfWorkDep
from ...dependencies.security import AdminDep, require_scope
from ...services.subscriptions import SubscriptionService
from ...types.dataclasses.api_keys import UserPrincipal
from ...types.enums.identity import UserScope


def get_subscription_service(uow: UnitOfWorkDep) -> SubscriptionService:
    return SubscriptionService(uow=uow)


SubscriptionServiceDep = Annotated[SubscriptionService, Depends(get_subscription_service)]
SubscriptionReadDep = Annotated[UserPrincipal, Depends(require_scope(UserScope.BILLING_READ))]

__all__ = ["AdminDep", "SubscriptionServiceDep", "SubscriptionReadDep"]
