from typing import Annotated

from fastapi import Depends

from ...datasources.postgresql.repositories.provider_admin import ProviderAdminRepository
from ...dependencies.resources import ResourcesDep
from ...dependencies.security import AdminDep
from ...services.credentials import CredentialCipher
from ...services.provider_admin import ProviderAdminService


def get_provider_admin(resources: ResourcesDep) -> ProviderAdminService:
    cipher = CredentialCipher(keys=resources.credential_keys) if resources.credential_keys else None
    return ProviderAdminService(
        accounts=ProviderAdminRepository(sessions=resources.sessions), cipher=cipher
    )


ProviderAdminDep = Annotated[ProviderAdminService, Depends(get_provider_admin)]

__all__ = ["AdminDep", "ProviderAdminDep"]
