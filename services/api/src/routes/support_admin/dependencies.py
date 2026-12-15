from typing import Annotated

from fastapi import Depends

from ...datasources.postgresql.repositories.support_admin import SupportRepository
from ...dependencies.resources import ResourcesDep
from ...dependencies.security import AdminDep, SupportDep
from ...services.support_admin import SupportService


def get_support_service(resources: ResourcesDep) -> SupportService:
    return SupportService(reader=SupportRepository(sessions=resources.sessions))


SupportServiceDep = Annotated[SupportService, Depends(get_support_service)]

__all__ = ["AdminDep", "SupportDep", "SupportServiceDep"]
