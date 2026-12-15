from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator

from ...config.constants import ANALYTICS_MAX_REPORT_ROWS, ANALYTICS_MAX_WINDOW_DAYS


class ReportWindow(BaseModel):
    start: AwareDatetime
    end: AwareDatetime
    limit: int = Field(default=100, ge=1, le=ANALYTICS_MAX_REPORT_ROWS)

    @model_validator(mode="after")
    def check_window(self) -> Self:
        if not self.start < self.end <= datetime.now(UTC):
            raise ValueError("Invalid report interval")
        if self.end - self.start > timedelta(days=ANALYTICS_MAX_WINDOW_DAYS):
            raise ValueError("Report interval exceeds 31 days")
        return self


class GenerationCount(BaseModel):
    status: Literal["completed", "failed", "cancelled"]
    generations: int = Field(ge=0)


class BillingTotal(BaseModel):
    unit: str
    entry_type: Literal["topup", "hold", "capture", "release", "refund", "adjustment"]
    entries: int = Field(ge=0)
    available_delta: str = Field(pattern=r"^-?[0-9]+$")
    reserved_delta: str = Field(pattern=r"^-?[0-9]+$")


class ProviderCostTotal(BaseModel):
    provider_id: UUID
    unit: str
    cost_kind: Literal["estimate", "charge", "adjustment"]
    entries: int = Field(ge=0)
    total: Decimal


class ProviderHealth(BaseModel):
    provider_id: UUID
    account_id: UUID
    available: bool
    balance: Decimal | None
    unit: str | None
    cooldown_until: AwareDatetime | None
    observed_at: AwareDatetime

    @field_validator("cooldown_until", "observed_at", mode="before")
    @classmethod
    def normalize_microseconds(cls, value: object) -> object:
        # ClickHouse returns explicit epoch microseconds, avoiding driver-dependent
        # timezone handling and Pydantic's seconds/milliseconds inference.
        if type(value) is int:
            return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=value)
        return value


class IngestionFreshness(BaseModel):
    family: Literal["generation", "ledger", "provider-cost", "provider-health"]
    latest_event_at: AwareDatetime | None
    latest_insert_at: AwareDatetime | None
    max_observed_delay_ms: int | None

    @field_validator("latest_event_at", "latest_insert_at", mode="before")
    @classmethod
    def normalize_microseconds(cls, value: object) -> object:
        if type(value) is int:
            return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=value)
        return value


class AnalyticsReport[T: BaseModel](BaseModel):
    as_of: AwareDatetime
    consistency: Literal["eventual"] = "eventual"
    start: AwareDatetime
    end: AwareDatetime
    items: list[T]


class TerminalPerformance(BaseModel):
    model_id: UUID
    provider_id: UUID
    operation: str
    terminal: int = Field(ge=1)
    completed: int = Field(ge=0)
    failed: int = Field(ge=0)
    cancelled: int = Field(ge=0)
    success_rate: float = Field(ge=0, le=1)
    quoted_credits: str = Field(pattern=r"^[0-9]+$")
    captured_credits: str = Field(pattern=r"^[0-9]+$")
    queue_p50_ms: int | None
    queue_p95_ms: int | None
    queue_p99_ms: int | None
    duration_p50_ms: int | None
    duration_p95_ms: int | None
    duration_p99_ms: int | None
    attempt_p50_ms: int | None
    attempt_p95_ms: int | None
    attempt_p99_ms: int | None
