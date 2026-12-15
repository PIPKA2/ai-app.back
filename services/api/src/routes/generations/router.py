from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response

from ...config.constants import (
    GENERATION_MAX_PAGE_SIZE,
    GENERATION_PAGE_SIZE,
    MAX_CREDIT_BALANCE,
    MAX_IDEMPOTENCY_KEY_LENGTH,
)
from ...errors.generation import InvalidGeneration
from ...types.dataclasses.generation import GenerationCursor
from .dependencies import GenerationReadDep, GenerationServiceDep, GenerationWriteDep
from .dto import (
    CreateGenerationRequest,
    CursorResponse,
    GenerationPageResponse,
    GenerationResponse,
    ModelRouteResponse,
    ProviderResponse,
    QuoteRequest,
    QuoteResponse,
)

router = APIRouter(prefix="/v1", tags=["Generations"])


@router.get("/providers")
async def providers(
    user: GenerationReadDep, service: GenerationServiceDep
) -> list[ProviderResponse]:
    routes = await service.catalog()
    return [
        ProviderResponse(slug=slug, display_name=name)
        for slug, name in sorted({(r.provider, r.provider_name) for r in routes})
    ]


@router.get("/models")
async def models(
    user: GenerationReadDep, service: GenerationServiceDep
) -> list[ModelRouteResponse]:
    routes = await service.catalog()
    result = []
    for route in routes:
        credits = route.pricing.get("credits")
        if (
            set(route.pricing) == {"credits"}
            and type(credits) is int
            and 0 <= credits <= MAX_CREDIT_BALANCE
        ):
            result.append(
                ModelRouteResponse(
                    model=route.model_slug,
                    display_name=route.model_name,
                    operation=route.operation,
                    provider=route.provider,
                    input_schema=route.input_schema,
                    price_rule_id=route.price_rule_id,
                    credits=credits,
                )
            )
    return result


@router.post("/generations/quote")
async def quote(
    body: QuoteRequest, user: GenerationWriteDep, service: GenerationServiceDep, response: Response
) -> QuoteResponse:
    value = await service.quote(body.to_request())
    response.headers["Cache-Control"] = "no-store"
    return QuoteResponse(
        price_rule_id=value.price_rule_id,
        price_version=value.price_version,
        credits=value.credits,
        valid_until=value.valid_until,
        providers=tuple(sorted({r.provider for r in value.routes})),
    )


@router.post("/generations", status_code=202)
async def create(
    body: CreateGenerationRequest,
    user: GenerationWriteDep,
    service: GenerationServiceDep,
    response: Response,
    key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=1, max_length=MAX_IDEMPOTENCY_KEY_LENGTH)
    ],
) -> GenerationResponse:
    record = await service.create(
        user_id=user.user.id,
        request=body.to_request(),
        key=key,
        price_rule_id=body.price_rule_id,
        credits=body.credits,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Location"] = f"/v1/generations/{record.id}"
    return GenerationResponse.from_record(record)


@router.get("/generations/{generation_id}")
async def get(
    generation_id: UUID, user: GenerationReadDep, service: GenerationServiceDep, response: Response
) -> GenerationResponse:
    response.headers["Cache-Control"] = "no-store"
    return GenerationResponse.from_record(
        await service.get(user_id=user.user.id, generation_id=generation_id)
    )


@router.get("/generations")
async def history(
    user: GenerationReadDep,
    service: GenerationServiceDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=GENERATION_MAX_PAGE_SIZE)] = GENERATION_PAGE_SIZE,
    before_at: Annotated[datetime | None, Query()] = None,
    before_id: Annotated[UUID | None, Query()] = None,
) -> GenerationPageResponse:
    if (before_at is None) != (before_id is None):
        raise InvalidGeneration()
    cursor = (
        GenerationCursor(created_at=before_at, id=before_id)
        if before_at is not None and before_id is not None
        else None
    )
    records = await service.history(user_id=user.user.id, cursor=cursor, limit=limit)
    items = records[:limit]
    response.headers["Cache-Control"] = "no-store"
    return GenerationPageResponse(
        items=[GenerationResponse.from_record(r) for r in items],
        next_cursor=CursorResponse(created_at=items[-1].created_at, id=items[-1].id)
        if len(records) > limit
        else None,
    )
