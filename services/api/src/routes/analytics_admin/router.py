from typing import Annotated

from fastapi import APIRouter, Query, Response

from ...types.dtos.analytics import (
    AnalyticsReport,
    BillingTotal,
    GenerationCount,
    ProviderCostTotal,
    ProviderHealth,
    ReportWindow,
)
from ...types.enums.analytics import ReportKind
from .dependencies import AdminDep, AnalyticsDep

router = APIRouter(prefix="/admin/v1/analytics", tags=["Admin analytics"])
WindowDep = Annotated[ReportWindow, Query()]


@router.get("/generations")
async def generations(
    actor: AdminDep, service: AnalyticsDep, window: WindowDep, response: Response
) -> AnalyticsReport[GenerationCount]:
    response.headers["Cache-Control"] = "no-store"
    return await service.report(
        actor=actor, kind=ReportKind.GENERATIONS, window=window, row=GenerationCount
    )


@router.get("/billing")
async def billing(
    actor: AdminDep, service: AnalyticsDep, window: WindowDep, response: Response
) -> AnalyticsReport[BillingTotal]:
    response.headers["Cache-Control"] = "no-store"
    return await service.report(
        actor=actor, kind=ReportKind.BILLING, window=window, row=BillingTotal
    )


@router.get("/provider-costs")
async def provider_costs(
    actor: AdminDep, service: AnalyticsDep, window: WindowDep, response: Response
) -> AnalyticsReport[ProviderCostTotal]:
    response.headers["Cache-Control"] = "no-store"
    return await service.report(
        actor=actor, kind=ReportKind.PROVIDER_COSTS, window=window, row=ProviderCostTotal
    )


@router.get("/provider-health")
async def provider_health(
    actor: AdminDep, service: AnalyticsDep, window: WindowDep, response: Response
) -> AnalyticsReport[ProviderHealth]:
    response.headers["Cache-Control"] = "no-store"
    return await service.report(
        actor=actor, kind=ReportKind.PROVIDER_HEALTH, window=window, row=ProviderHealth
    )
