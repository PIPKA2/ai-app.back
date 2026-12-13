from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from ai_types.interfaces import BModel

from ...config.constants import MAX_CREDIT_BALANCE


class CreateCatalogRequest(BModel):
    slug: Annotated[str, StringConstraints(pattern=r'^[a-z0-9][a-z0-9_-]{0,62}$')]
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class CatalogStatusRequest(BModel):
    enabled: bool = Field(strict=True)


class ApproveRouteRequest(BModel):
    provider_id: UUID
    model_id: UUID
    manifest_version: int = Field(ge=1, le=2**31 - 1, strict=True)
    external_model_id: str = Field(min_length=1, max_length=256)
    operation: Literal['text-to-image', 'text-to-video']


class PublishPriceRequest(BModel):
    operation: Literal['text-to-image', 'text-to-video']
    credits: int = Field(ge=0, le=MAX_CREDIT_BALANCE, strict=True)


class CatalogResponse(BModel):
    id: UUID
    enabled: bool


class PriceResponse(BModel):
    id: UUID
    version: int
    credits: int
