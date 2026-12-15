from collections.abc import Awaitable, Callable
from typing import (
    Annotated,
    cast,
)

from fastapi import Depends
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from ..config.constants import KEY_PREFIX
from ..datasources.redis.repositories.user_sessions import UserSessionStore
from ..errors.identity import InvalidSession, PermissionDenied
from ..services.api_keys import APIKeyService
from ..services.identity import IdentityService
from ..types.dataclasses.api_keys import UserPrincipal
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.enums.identity import UserScope
from ..types.protocols.user_sessions import SessionRedis
from .database import UnitOfWorkDep
from .resources import PasswordServiceDep, ResourcesDep


def get_identity_service(
    resources: ResourcesDep,
    uow: UnitOfWorkDep,
    passwords: PasswordServiceDep,
) -> IdentityService:
    return IdentityService(
        uow=uow,
        sessions=UserSessionStore(redis_auth=cast(SessionRedis, resources.redis_auth)),
        passwords=passwords,
    )


IdentityServiceDep = Annotated[IdentityService, Depends(get_identity_service)]
BearerDep = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


async def get_current_user(
    credentials: BearerDep, service: IdentityServiceDep
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise InvalidSession()
    if credentials.credentials.startswith(KEY_PREFIX):
        raise PermissionDenied()
    return await service.authenticate(credentials.credentials)


CurrentUserDep = Annotated[AuthenticatedUser, Depends(get_current_user)]


def get_api_key_service(uow: UnitOfWorkDep) -> APIKeyService:
    return APIKeyService(uow=uow)


APIKeyServiceDep = Annotated[APIKeyService, Depends(get_api_key_service)]


async def get_current_principal(
    credentials: BearerDep,
    service: IdentityServiceDep,
    keys: APIKeyServiceDep,
) -> UserPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise InvalidSession()
    if credentials.credentials.startswith(KEY_PREFIX):
        return await keys.authenticate(credentials.credentials)
    actor = await service.authenticate(credentials.credentials)
    return UserPrincipal(user=actor.user, scopes=frozenset(UserScope))


PrincipalDep = Annotated[UserPrincipal, Depends(get_current_principal)]


def require_scope(scope: UserScope) -> Callable[..., Awaitable[UserPrincipal]]:
    async def dependency(principal: PrincipalDep) -> UserPrincipal:
        if scope not in principal.scopes:
            raise PermissionDenied()
        return principal

    return dependency


async def require_admin(user: CurrentUserDep) -> AuthenticatedUser:
    if user.user.role != "admin":
        raise PermissionDenied()
    return user


AdminDep = Annotated[AuthenticatedUser, Depends(require_admin)]


async def require_support(user: CurrentUserDep) -> AuthenticatedUser:
    if user.user.role not in {"support", "admin"}:
        raise PermissionDenied()
    return user


SupportDep = Annotated[AuthenticatedUser, Depends(require_support)]
