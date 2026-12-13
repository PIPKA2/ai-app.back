from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from ..enums.generation import GenerationStatus


@dataclass(frozen=True, slots=True, kw_only=True)
class CatalogRoute:
    id: UUID
    model_id: UUID
    model_slug: str
    model_name: str
    provider_id: UUID
    provider: str
    provider_name: str
    operation: str
    manifest_digest: str
    input_schema: dict[str, object]
    price_rule_id: UUID
    price_version: int
    pricing: dict[str, object]
    valid_until: datetime | None


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationRequest:
    model: str
    operation: str
    provider: str | None
    payload: dict[str, object] = field(repr=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationQuote:
    price_rule_id: UUID
    price_version: int
    credits: int
    valid_until: datetime | None
    routes: tuple[CatalogRoute, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationRecord:
    id: UUID
    user_id: UUID
    model_id: UUID
    operation: str
    requested_provider_id: UUID | None
    price_rule_id: UUID
    quoted_price: int
    status: GenerationStatus
    created_at: datetime
    deadline_at: datetime
    request_hash: bytes = field(repr=False)
    state_version: int = 0
    error_code: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationCursor:
    created_at: datetime
    id: UUID
