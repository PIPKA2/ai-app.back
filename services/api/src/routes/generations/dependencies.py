from typing import Annotated, cast

from fastapi import Depends

from ...datasources.postgresql.repositories.registry import RegistryCatalogRepository
from ...datasources.redis.repositories.registry import RedisInstanceRegistry
from ...dependencies.database import UnitOfWorkDep
from ...dependencies.resources import ResourcesDep
from ...dependencies.security import require_scope
from ...services.generation import GenerationService
from ...types.dataclasses.api_keys import UserPrincipal
from ...types.enums.identity import UserScope
from ...types.protocols.registry import RegistryRedis


def get_generation_service(uow: UnitOfWorkDep, resources: ResourcesDep) -> GenerationService:
    return GenerationService(
        uow=uow,
        registry=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
        registry_catalog=RegistryCatalogRepository(sessions=resources.sessions),
    )


GenerationServiceDep = Annotated[GenerationService, Depends(get_generation_service)]
GenerationReadDep = Annotated[UserPrincipal, Depends(require_scope(UserScope.GENERATION_READ))]
GenerationWriteDep = Annotated[UserPrincipal, Depends(require_scope(UserScope.GENERATION_WRITE))]
