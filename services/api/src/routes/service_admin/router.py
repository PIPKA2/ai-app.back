from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Response

from .dependencies import AdminDep, ServiceAdminDep
from .dto import ProvisionRequest, ProvisionResponse, ServiceStatusRequest


router = APIRouter(prefix='/admin/v1', tags=['Admin service identities'])
ProviderSlug = Annotated[str, Path(pattern=r'^[a-z0-9][a-z0-9_-]{0,62}$')]


@router.post('/providers/{provider}/services', status_code=201)
async def provision(provider: ProviderSlug, body: ProvisionRequest, actor: AdminDep,
                    service: ServiceAdminDep, response: Response) -> ProvisionResponse:
    value = await service.provision(actor=actor, provider=provider, name=body.name)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return ProvisionResponse.from_service(value)


@router.post('/services/{service_id}/rotate')
async def rotate(service_id: UUID, actor: AdminDep, service: ServiceAdminDep,
                 response: Response) -> ProvisionResponse:
    value = await service.rotate(actor=actor, service_id=service_id)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return ProvisionResponse.from_service(value)


@router.patch('/services/{service_id}', status_code=204, response_class=Response)
async def set_status(service_id: UUID, body: ServiceStatusRequest, actor: AdminDep,
                     service: ServiceAdminDep) -> Response:
    await service.set_enabled(actor=actor, service_id=service_id, enabled=body.enabled)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})
