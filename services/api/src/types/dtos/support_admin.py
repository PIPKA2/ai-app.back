from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ..enums.generation import GenerationStatus


class SupportPageQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    before_at: AwareDatetime | None = None
    before_id: UUID | None = None

    @model_validator(mode="after")
    def complete_cursor(self) -> Self:
        if (self.before_at is None) != (self.before_id is None):
            raise ValueError("Both cursor values are required")
        return self


class UserQuery(SupportPageQuery):
    user_id: UUID | None = None
    email: str | None = Field(default=None, min_length=3, max_length=320)


class GenerationQuery(SupportPageQuery):
    generation_id: UUID | None = None
    user_id: UUID | None = None
    status: GenerationStatus | None = None


class SupportCursor(BaseModel):
    created_at: AwareDatetime
    id: UUID


class SupportUser(BaseModel):
    id: UUID
    email: str
    role: Literal["user", "support", "admin"]
    status: Literal["active", "suspended", "deleted"]
    created_at: AwareDatetime


class SupportGeneration(BaseModel):
    id: UUID
    user_id: UUID
    model_id: UUID
    operation: str
    requested_provider_id: UUID | None
    quoted_price: int
    status: GenerationStatus
    created_at: AwareDatetime
    deadline_at: AwareDatetime
    state_version: int


class SupportLedgerEntry(BaseModel):
    id: UUID
    entry_type: str
    delta_available: int
    delta_reserved: int
    available_after: int
    reserved_after: int
    generation_id: UUID | None
    actor_id: UUID | None
    created_at: AwareDatetime


class SupportPage[T: BaseModel](BaseModel):
    items: list[T]
    next_cursor: SupportCursor | None


class SupportWallet(BaseModel):
    id: UUID
    user_id: UUID
    unit: str
    available_balance: int
    reserved_balance: int
    version: int
    ledger: SupportPage[SupportLedgerEntry]


class SupportProvider(BaseModel):
    id: UUID
    slug: str
    display_name: str
    enabled: bool
    priority: int
    created_at: AwareDatetime


class WorkerQuery(BaseModel):
    provider: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")


class WorkerObservation(BaseModel):
    instance_id: UUID
    service_id: UUID
    provider: str
    adapter_version: str
    manifest_version: int
    manifest_digest: str
    ready: bool
    draining: bool


class WorkerObservations(BaseModel):
    observed_at: AwareDatetime
    items: list[WorkerObservation]


class ReconciliationRequest(BaseModel):
    model_config = {"extra": "forbid"}
    action: Literal["resume_polling"]
    expected_fence: int = Field(ge=1, le=2**63 - 3, strict=True)
    expected_state_version: int = Field(ge=1, le=2**63 - 2, strict=True)
    evidence_ref: UUID
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReconciliationResponse(BaseModel):
    generation_id: UUID
    attempt_id: UUID
    state_version: int
    fence: int
    status: Literal["processing"] = "processing"


class QueueQuery(BaseModel):
    provider: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")


class QueueObservation(BaseModel):
    name: str
    provisioned: bool
    messages_ready: int | None = Field(default=None, ge=0)
    messages_unacknowledged: int | None = Field(default=None, ge=0)


class QueueObservations(BaseModel):
    observed_at: AwareDatetime
    items: list[QueueObservation]
