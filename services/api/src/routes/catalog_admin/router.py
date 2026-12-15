from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Response

from ai_types.dtos.v1.manifest import ProviderManifest

from ...types.enums.catalog_admin import CatalogResource
from .dependencies import AdminDep, CatalogAdminDep
from .dto import (ApproveRouteRequest, CatalogResponse, CatalogStatusRequest, CreateCatalogRequest,
                  DispatchCostRequest, DispatchLimitRequest, PriceResponse, PublishPriceRequest)


router = APIRouter(prefix='/admin/v1/catalog', tags=['Admin catalog'])


@router.post('/{resource}', status_code=201)
async def create(resource: Literal['provider', 'model'], body: CreateCatalogRequest,
                 actor: AdminDep, service: CatalogAdminDep, response: Response) -> CatalogResponse:
    result = await service.create(actor=actor, resource=CatalogResource(resource),
                                  slug=body.slug, display_name=body.display_name)
    response.headers['Cache-Control'] = 'no-store'
    return CatalogResponse(id=result.id, enabled=result.enabled)


@router.patch('/{resource}/{resource_id}')
async def set_enabled(resource: CatalogResource, resource_id: UUID, body: CatalogStatusRequest,
                      actor: AdminDep, service: CatalogAdminDep, response: Response) -> CatalogResponse:
    result = await service.set_enabled(actor=actor, resource=resource, resource_id=resource_id, enabled=body.enabled)
    response.headers['Cache-Control'] = 'no-store'
    return CatalogResponse(id=result.id, enabled=result.enabled)


@router.get('/providers/{provider_id}/manifests/{manifest_version}')
async def read_manifest(provider_id: UUID, manifest_version: int, actor: AdminDep,
                        service: CatalogAdminDep, response: Response) -> ProviderManifest:
    result = await service.read_manifest(actor=actor, provider_id=provider_id, manifest_version=manifest_version)
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.post('/routes/approve', status_code=201)
async def approve(body: ApproveRouteRequest, actor: AdminDep, service: CatalogAdminDep,
                  response: Response) -> CatalogResponse:
    result = await service.approve(actor=actor, **body.model_dump())
    response.headers['Cache-Control'] = 'no-store'
    return CatalogResponse(id=result.id, enabled=result.enabled)


@router.post('/models/{model_id}/prices')
async def publish_price(model_id: UUID, body: PublishPriceRequest, actor: AdminDep,
                        service: CatalogAdminDep, response: Response) -> PriceResponse:
    result = await service.publish_price(actor=actor, model_id=model_id, **body.model_dump())
    response.headers['Cache-Control'] = 'no-store'
    return PriceResponse(id=result.id, version=result.version, credits=result.credits)


@router.put('/providers/{provider_id}/dispatch-limits', status_code=204, response_class=Response)
async def set_dispatch_limit(provider_id: UUID, body: DispatchLimitRequest,
                             actor: AdminDep, service: CatalogAdminDep) -> Response:
    await service.set_dispatch_limit(actor=actor, provider_id=provider_id,
                                     max_active_tasks=body.max_active_tasks)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


@router.put('/routes/{route_id}/dispatch-cost', status_code=204, response_class=Response)
async def set_dispatch_cost(route_id: UUID, body: DispatchCostRequest,
                            actor: AdminDep, service: CatalogAdminDep) -> Response:
    await service.set_dispatch_cost(actor=actor, route_id=route_id,
                                    estimated_cost=body.estimated_cost, cost_unit=body.cost_unit)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})
