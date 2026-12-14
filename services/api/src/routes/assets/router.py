from uuid import UUID

from fastapi import APIRouter, Response

from ...config.constants import ASSET_DOWNLOAD_TTL
from .dependencies import AssetReadDep, AssetServiceDep
from .dto import AssetDownloadResponse, AssetListResponse, AssetResponse


router = APIRouter(prefix='/v1', tags=['Assets'])


@router.get('/generations/{generation_id}/assets')
async def list_assets(generation_id: UUID, user: AssetReadDep, service: AssetServiceDep,
                      response: Response) -> AssetListResponse:
    assets = await service.list(user_id=user.user.id, generation_id=generation_id)
    response.headers['Cache-Control'] = 'no-store'
    return AssetListResponse(items=[AssetResponse.from_record(asset) for asset in assets])


@router.post('/assets/{asset_id}/download')
async def download(asset_id: UUID, user: AssetReadDep, service: AssetServiceDep,
                   response: Response) -> AssetDownloadResponse:
    url = await service.download(user_id=user.user.id, asset_id=asset_id)
    response.headers['Cache-Control'] = 'no-store'
    return AssetDownloadResponse(download_url=url, expires_in=ASSET_DOWNLOAD_TTL)
