from typing import Annotated

from fastapi import Depends

from ...dependencies.database import UnitOfWorkDep
from ...dependencies.security import require_admin, require_scope
from ...services.billing import BillingService
from ...types.dataclasses.api_keys import UserPrincipal
from ...types.dataclasses.authenticated_user import AuthenticatedUser
from ...types.enums.identity import UserScope


def get_billing_service(uow: UnitOfWorkDep) -> BillingService:
    return BillingService(uow=uow)


BillingServiceDep = Annotated[BillingService, Depends(get_billing_service)]


BillingReadDep = Annotated[UserPrincipal, Depends(require_scope(UserScope.BILLING_READ))]

BillingAdminDep = Annotated[AuthenticatedUser, Depends(require_admin)]
