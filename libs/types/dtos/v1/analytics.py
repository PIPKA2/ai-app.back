import re
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from ai_types._types.operation import OperationName
from ai_types.schemas.base import Contract
from pydantic import AwareDatetime, BeforeValidator, Field, PlainSerializer, model_validator


class TerminalGenerationFacts(Contract):
    user_ref: UUID
    model_id: UUID
    provider_id: UUID
    account_id: UUID
    operation: OperationName
    quoted_credits: int = Field(ge=0, le=2**63 - 1, strict=True)
    captured_credits: int = Field(ge=0, le=2**63 - 1, strict=True)
    queue_latency_ms: int | None = Field(default=None, ge=0, le=2**63 - 1, strict=True)
    duration_ms: int | None = Field(default=None, ge=0, le=2**63 - 1, strict=True)
    attempt_duration_ms: int | None = Field(default=None, ge=0, le=2**63 - 1, strict=True)
    error_code: Literal["UPSTREAM_FAILED", "UPSTREAM_CANCELLED"] | None = None


class GenerationEvent(Contract):
    """Sanitized immutable projection of a committed generation transition."""

    schema_version: Literal[1, 2]
    event_id: UUID
    occurred_at: AwareDatetime
    event_type: Literal[
        "generation.created",
        "generation.dispatched",
        "generation.submitting",
        "generation.processing",
        "generation.uploading",
        "generation.needs_reconciliation",
        "generation.completed",
        "generation.failed",
        "generation.cancelled",
    ]
    generation_id: UUID
    attempt_id: UUID | None = None
    model_id: UUID | None = None
    operation: OperationName | None = None
    status: Literal[
        "queued",
        "dispatched",
        "submitting",
        "processing",
        "uploading",
        "needs_reconciliation",
        "completed",
        "failed",
        "cancelled",
    ]
    state_version: int = Field(ge=0, le=2**63 - 1, strict=True)
    terminal: TerminalGenerationFacts | None = None

    @model_validator(mode="after")
    def validate_transition(self) -> Self:
        if self.schema_version == 2:
            terminal = self.terminal
            if terminal is None or self.status not in ("completed", "failed", "cancelled"):
                raise ValueError("Version 2 requires terminal facts")
            expected = terminal.quoted_credits if self.status == "completed" else 0
            code = {
                "completed": None, "failed": "UPSTREAM_FAILED", "cancelled": "UPSTREAM_CANCELLED",
            }[self.status]
            if terminal.captured_credits != expected or terminal.error_code != code:
                raise ValueError("Inconsistent terminal facts")
        elif self.terminal is not None:
            raise ValueError("Terminal facts require schema version 2")
        if self.event_type == "generation.created":
            if (
                self.status != "queued"
                or self.state_version != 0
                or self.attempt_id is not None
                or self.model_id is None
                or self.operation is None
            ):
                raise ValueError("Invalid creation event")
        elif (
            self.event_type != f"generation.{self.status}"
            or self.status == "queued"
            or self.state_version == 0
            or self.attempt_id is None
            or self.model_id is not None
            or self.operation is not None
        ):
            raise ValueError("Invalid attempt transition")
        return self


SignedCredits = Annotated[int, Field(ge=-(2**63), le=2**63 - 1, strict=True)]
CreditBalance = Annotated[int, Field(ge=0, le=2**63 - 1, strict=True)]


class BillingEvent(Contract):
    """Immutable ledger fact, in credits rather than cash revenue."""

    schema_version: Literal[1]
    event_id: UUID
    event_type: Literal["billing.ledger.recorded"]
    occurred_at: AwareDatetime
    wallet_id: UUID
    user_ref: UUID
    generation_id: UUID | None = None
    entry_type: Literal["topup", "hold", "capture", "release", "refund", "adjustment"]
    unit: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,31}$")
    delta_available: SignedCredits
    delta_reserved: SignedCredits
    available_after: CreditBalance
    reserved_after: CreditBalance


def parse_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"-?[0-9]{1,16}(\.[0-9]{1,8})?", value):
        raise ValueError("Expected exact decimal string")
    return Decimal(value)


ProviderAmount = Annotated[
    Decimal,
    BeforeValidator(parse_decimal),
    Field(max_digits=24, decimal_places=8, allow_inf_nan=False),
    PlainSerializer(lambda value: format(value, 'f'), return_type=str, when_used='json'),
]
ProviderUnit = Annotated[str, Field(pattern=r"^[A-Z0-9_]{1,32}$")]


class ProviderCostEvent(Contract):
    schema_version: Literal[1]
    event_id: UUID
    occurred_at: AwareDatetime
    event_type: Literal["provider.cost.recorded"]
    provider_id: UUID
    account_id: UUID
    generation_id: UUID
    attempt_id: UUID
    cost_kind: Literal["estimate", "charge", "adjustment"]
    amount: ProviderAmount
    unit: ProviderUnit

    @model_validator(mode="after")
    def validate_amount(self) -> Self:
        if self.cost_kind != "adjustment" and self.amount < 0:
            raise ValueError("Negative provider cost")
        return self


class ProviderHealthEvent(Contract):
    schema_version: Literal[1]
    event_id: UUID
    occurred_at: AwareDatetime
    event_type: Literal["provider.health.observed"]
    provider_id: UUID
    account_id: UUID
    available: bool = Field(strict=True)
    balance: ProviderAmount | None = None
    unit: ProviderUnit | None = None
    cooldown_until: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_balance(self) -> Self:
        if self.available:
            if self.balance is None or self.balance < 0 or self.unit is None:
                raise ValueError("Missing observed balance")
        elif self.balance is not None or self.unit is not None:
            raise ValueError("Unavailable account cannot report fresh balance")
        return self


type AnalyticsEvent = GenerationEvent | BillingEvent | ProviderCostEvent | ProviderHealthEvent


def validate_analytics_event(payload: dict[str, object]) -> AnalyticsEvent:
    if type(payload.get("schema_version")) is not int:
        raise ValueError("Invalid analytics version")
    if payload.get("event_type") == "billing.ledger.recorded":
        return BillingEvent.model_validate(payload)
    if payload.get("event_type") == "provider.cost.recorded":
        return ProviderCostEvent.model_validate(payload)
    if payload.get("event_type") == "provider.health.observed":
        return ProviderHealthEvent.model_validate(payload)
    return GenerationEvent.model_validate(payload)
