from typing import Annotated, cast

from fastapi import Depends

from ...datasources.postgresql.repositories.attempt_claims import AttemptClaimRepository
from ...datasources.postgresql.repositories.submit_intents import PostgreSQLSubmitIntents
from ...datasources.redis.repositories.registry import RedisInstanceRegistry
from ...dependencies.resources import ResourcesDep
from ...services.attempt_claims import AttemptClaimService, SubmitIntentService
from ...types.protocols.registry import RegistryRedis
from ..service_auth.dependencies import ServiceIdentityDep


def get_claim_service(resources: ResourcesDep) -> AttemptClaimService:
    return AttemptClaimService(repository=AttemptClaimRepository(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)))


def get_intent_service(resources: ResourcesDep) -> SubmitIntentService:
    return SubmitIntentService(repository=PostgreSQLSubmitIntents(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)))


ClaimServiceDep = Annotated[AttemptClaimService, Depends(get_claim_service)]
IntentServiceDep = Annotated[SubmitIntentService, Depends(get_intent_service)]

__all__ = ['ClaimServiceDep', 'IntentServiceDep', 'ServiceIdentityDep']
