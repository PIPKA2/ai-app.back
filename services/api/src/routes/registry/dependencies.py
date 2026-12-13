from typing import Annotated, cast

from fastapi import Depends

from ...datasources.postgresql.repositories.registry import RegistryCatalogRepository
from ...datasources.redis.repositories.registry import RedisInstanceRegistry
from ...dependencies.resources import ResourcesDep
from ...services.registry import RegistryService
from ...types.protocols.registry import RegistryRedis
from ..service_auth.dependencies import ServiceIdentityDep


def get_registry(resources: ResourcesDep) -> RegistryService:
    return RegistryService(
        catalog=RegistryCatalogRepository(sessions=resources.sessions),
        registry=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
    )


RegistryServiceDep = Annotated[RegistryService, Depends(get_registry)]

__all__ = ['RegistryServiceDep', 'ServiceIdentityDep']
