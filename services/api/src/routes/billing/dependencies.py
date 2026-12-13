from typing import Annotated

from fastapi import Depends

from ...services.billing import BillingService
from ..dependencies import UnitOfWorkDep


def get_billing_service(uow: UnitOfWorkDep) -> BillingService:
    return BillingService(uow=uow)


BillingServiceDep = Annotated[BillingService, Depends(get_billing_service)]
