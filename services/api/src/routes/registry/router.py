from fastapi import APIRouter, Response

from .dependencies import RegistryServiceDep, ServiceIdentityDep
from .dto import InstanceHeartbeat, InstanceLease, RegisterInstance, UnregisterRequest


router = APIRouter(prefix='/internal/v1/registry', tags=['Provider registry'])


@router.post('/register')
async def register(body: RegisterInstance, identity: ServiceIdentityDep,
                   service: RegistryServiceDep, response: Response) -> InstanceLease:
    lease = await service.register(identity=identity, request=body)
    response.headers['Cache-Control'] = 'no-store'
    return lease


@router.post('/heartbeat')
async def heartbeat(body: InstanceHeartbeat, identity: ServiceIdentityDep,
                    service: RegistryServiceDep, response: Response) -> InstanceLease:
    lease = await service.heartbeat(identity=identity, request=body)
    response.headers['Cache-Control'] = 'no-store'
    return lease


@router.post('/unregister', status_code=204, response_class=Response)
async def unregister(body: UnregisterRequest, identity: ServiceIdentityDep,
                     service: RegistryServiceDep) -> Response:
    await service.unregister(identity=identity, instance_id=body.instance_id)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})
