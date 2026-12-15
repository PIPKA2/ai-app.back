from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from .dependencies import AdminDep, SupportDep, SupportServiceDep
from .dto import (
    GenerationQuery,
    QueueObservations,
    QueueQuery,
    ReconciliationRequest,
    ReconciliationResponse,
    SupportGeneration,
    SupportPage,
    SupportPageQuery,
    SupportProvider,
    SupportUser,
    SupportWallet,
    UserQuery,
    WorkerObservations,
    WorkerQuery,
)

router = APIRouter(prefix="/admin/v1", tags=["Admin support"])


@router.get("/users")
async def users(
    actor: AdminDep, service: SupportServiceDep, query: Annotated[UserQuery, Query()],
    response: Response,
) -> SupportPage[SupportUser]:
    response.headers["Cache-Control"] = "no-store"
    return await service.users(actor=actor, query=query)


@router.get("/users/{user_id}/wallet")
async def wallet(
    user_id: UUID, actor: AdminDep, service: SupportServiceDep,
    query: Annotated[SupportPageQuery, Query()], response: Response,
) -> SupportWallet:
    response.headers["Cache-Control"] = "no-store"
    return await service.wallet(actor=actor, user_id=user_id, query=query)


@router.get("/generations")
async def generations(
    actor: SupportDep, service: SupportServiceDep, query: Annotated[GenerationQuery, Query()],
    response: Response,
) -> SupportPage[SupportGeneration]:
    response.headers["Cache-Control"] = "no-store"
    return await service.generations(actor=actor, query=query)


@router.get("/providers")
async def providers(
    actor: AdminDep, service: SupportServiceDep, query: Annotated[SupportPageQuery, Query()],
    response: Response,
) -> SupportPage[SupportProvider]:
    response.headers["Cache-Control"] = "no-store"
    return await service.providers(actor=actor, query=query)


@router.get("/workers")
async def workers(
    actor: AdminDep, service: SupportServiceDep, query: Annotated[WorkerQuery, Query()],
    response: Response,
) -> WorkerObservations:
    response.headers["Cache-Control"] = "no-store"
    return await service.workers(actor=actor, query=query)


@router.post("/attempts/{attempt_id}/reconcile")
async def reconcile(
    attempt_id: UUID, body: ReconciliationRequest, actor: AdminDep,
    service: SupportServiceDep, response: Response,
) -> ReconciliationResponse:
    response.headers["Cache-Control"] = "no-store"
    return await service.reconcile(actor=actor, attempt_id=attempt_id, request=body)


@router.get("/queues")
async def queues(
    actor: AdminDep, service: SupportServiceDep, query: Annotated[QueueQuery, Query()],
    response: Response,
) -> QueueObservations:
    response.headers["Cache-Control"] = "no-store"
    return await service.queues(actor=actor, query=query)
