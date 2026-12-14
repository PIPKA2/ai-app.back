from typing import Annotated

from fastapi import Depends

from ...datasources.postgresql.repositories.assets import PostgreSQLAssets
from ...dependencies.resources import ResourcesDep
from ...dependencies.security import require_scope
from ...services.assets import AssetService
from ...types.dataclasses.api_keys import UserPrincipal
from ...types.enums.identity import UserScope


def get_asset_service(resources: ResourcesDep) -> AssetService:
    return AssetService(repository=PostgreSQLAssets(sessions=resources.sessions),
                        signer=resources.asset_download_signer)


AssetServiceDep = Annotated[AssetService, Depends(get_asset_service)]
AssetReadDep = Annotated[UserPrincipal, Depends(require_scope(UserScope.GENERATION_READ))]
