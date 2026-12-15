from typing import Annotated

from fastapi import Depends

from ...datasources.postgresql.repositories.catalog_admin import CatalogAdminRepository
from ...dependencies.resources import ResourcesDep
from ...dependencies.security import AdminDep
from ...services.catalog_admin import CatalogAdminService


def get_catalog_admin(resources: ResourcesDep) -> CatalogAdminService:
    return CatalogAdminService(catalog=CatalogAdminRepository(sessions=resources.sessions))


CatalogAdminDep = Annotated[CatalogAdminService, Depends(get_catalog_admin)]

__all__ = ["AdminDep", "CatalogAdminDep"]
