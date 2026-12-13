from typing import (
    Annotated,
    cast,
)

from fastapi import Depends
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from ...domain.identity.errors import InvalidSession
from ...repositories.user_sessions import (
    SessionRedis,
    UserSessionStore,
)
from ...services.identity import (
    AuthenticatedUser,
    IdentityService,
)
from ...services.passwords import PasswordService
from ..dependencies import (
    ResourcesDep,
    UnitOfWorkDep,
)


def get_identity_service(resources: ResourcesDep, uow: UnitOfWorkDep) -> IdentityService:
    return IdentityService(
        uow=uow, sessions=UserSessionStore(redis_auth=cast(SessionRedis, resources.redis_auth)),
        passwords=PasswordService(),
    )


IdentityServiceDep = Annotated[IdentityService, Depends(get_identity_service)]
BearerDep = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


async def get_current_user(credentials: BearerDep, service: IdentityServiceDep) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise InvalidSession()
    return await service.authenticate(credentials.credentials)


CurrentUserDep = Annotated[AuthenticatedUser, Depends(get_current_user)]
