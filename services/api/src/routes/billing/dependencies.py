from typing import Annotated

from fastapi import Depends

from ...services.billing import BillingService
from ...types.dataclasses.api_keys import UserPrincipal
from ...types.enums.identity import UserScope
from ..auth.dependencies import require_scope
from ...dependencies import UnitOfWorkDep


def get_billing_service(uow: UnitOfWorkDep) -> BillingService:
    return BillingService(uow=uow)


BillingServiceDep = Annotated[BillingService, Depends(get_billing_service)]


BillingReadDep = Annotated[UserPrincipal, Depends(require_scope(UserScope.BILLING_READ))]
