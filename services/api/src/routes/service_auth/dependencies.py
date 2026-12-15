from typing import Annotated, cast

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ...datasources.postgresql.repositories.service_auth import ServiceIdentityRepository
from ...datasources.redis.repositories.service_sessions import ServiceSessionStore
from ...dependencies.resources import PasswordServiceDep, ResourcesDep
from ...errors.service_auth import InvalidServiceSession
from ...services.service_auth import ServiceAuthService
from ...types.dataclasses.registry import ServiceIdentity
from ...types.protocols.service_auth import ServiceAuthRedis


def get_service_auth(resources: ResourcesDep, passwords: PasswordServiceDep) -> ServiceAuthService:
    return ServiceAuthService(
        identities=ServiceIdentityRepository(sessions=resources.sessions),
        sessions=ServiceSessionStore(redis_auth=cast(ServiceAuthRedis, resources.redis_auth)),
        passwords=passwords,
    )


ServiceAuthDep = Annotated[ServiceAuthService, Depends(get_service_auth)]
ServiceBearerDep = Annotated[
    HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
]


async def get_service_identity(
    credentials: ServiceBearerDep, service: ServiceAuthDep
) -> ServiceIdentity:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise InvalidServiceSession()
    return await service.authenticate(credentials.credentials)


ServiceIdentityDep = Annotated[ServiceIdentity, Depends(get_service_identity)]
