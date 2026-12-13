from fastapi import APIRouter, Request, Response

from .dependencies import ServiceAuthDep
from .dto import ExchangeRequest, ServiceRefreshRequest, ServiceTokenResponse


router = APIRouter(prefix='/internal/v1/auth', tags=['Service authentication'])


@router.post('/exchange')
async def exchange(body: ExchangeRequest, request: Request, response: Response,
                   service: ServiceAuthDep) -> ServiceTokenResponse:
    pair = await service.exchange(service_id=body.service_id,
                                  bootstrap_secret=body.bootstrap_secret.get_secret_value(),
                                  ip=request.client.host if request.client else 'unknown')
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return ServiceTokenResponse.from_pair(pair)


@router.post('/refresh')
async def refresh(body: ServiceRefreshRequest, request: Request, response: Response,
                  service: ServiceAuthDep) -> ServiceTokenResponse:
    pair = await service.refresh(token=body.refresh_token.get_secret_value(),
                                 ip=request.client.host if request.client else 'unknown')
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return ServiceTokenResponse.from_pair(pair)
