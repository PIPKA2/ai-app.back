from typing import Annotated, cast

from fastapi import Depends

from ...datasources.postgresql.repositories.reconciliation_admin import ReconciliationRepository
from ...datasources.postgresql.repositories.support_admin import SupportRepository
from ...datasources.redis.repositories.registry import RedisInstanceRegistry
from ...dependencies.resources import ResourcesDep
from ...dependencies.security import AdminDep, SupportDep
from ...services.support_admin import SupportService
from ...types.protocols.registry import RegistryRedis


def get_support_service(resources: ResourcesDep) -> SupportService:
    return SupportService(
        reader=SupportRepository(sessions=resources.sessions),
        reconciliation=ReconciliationRepository(sessions=resources.sessions),
        queues=resources.queue_reader,
        workers=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
    )


SupportServiceDep = Annotated[SupportService, Depends(get_support_service)]

__all__ = ["AdminDep", "SupportDep", "SupportServiceDep"]
