from typing import Annotated

from fastapi import Depends

from ...dependencies.security import (
    APIKeyServiceDep,
    CurrentUserDep,
    IdentityServiceDep,
    require_scope,
)
from ...types.dataclasses.api_keys import UserPrincipal
from ...types.enums.identity import UserScope


ProfileDep = Annotated[UserPrincipal, Depends(require_scope(UserScope.PROFILE_READ))]

__all__ = ["APIKeyServiceDep", "CurrentUserDep", "IdentityServiceDep", "ProfileDep"]
