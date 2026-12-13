from typing import Annotated

from fastapi import Depends

from ...datasources.postgresql.repositories.service_auth import ServiceIdentityRepository
from ...dependencies.resources import PasswordServiceDep, ResourcesDep
from ...dependencies.security import AdminDep
from ...services.service_auth import ServiceAdminService


def get_service_admin(resources: ResourcesDep, passwords: PasswordServiceDep) -> ServiceAdminService:
    return ServiceAdminService(identities=ServiceIdentityRepository(sessions=resources.sessions),
                               passwords=passwords)


ServiceAdminDep = Annotated[ServiceAdminService, Depends(get_service_admin)]

__all__ = ['AdminDep', 'ServiceAdminDep']
