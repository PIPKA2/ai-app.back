from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class ApphudResponseModel(BaseModel):
    # Vendor may add fields; deliberately discard unrelated PII and device tokens.
    model_config = ConfigDict(extra="ignore", frozen=True, hide_input_in_errors=True)


class ApphudSubscription(ApphudResponseModel):
    id: str = Field(min_length=1, max_length=256)
    product_id: str = Field(min_length=1, max_length=256)
    status: str = Field(min_length=1, max_length=64)
    environment: Literal["sandbox", "production"]
    store: str = Field(min_length=1, max_length=64)
    started_at: AwareDatetime
    expires_at: AwareDatetime | None
    cancelled_at: AwareDatetime | None = None
    autorenew_enabled: bool
    in_retry_billing: bool = False


class ApphudCustomer(ApphudResponseModel):
    user_id: str = Field(min_length=1, max_length=256)
    subscriptions: tuple[ApphudSubscription, ...] = Field(max_length=512)


class ApphudData(ApphudResponseModel):
    results: ApphudCustomer


class ApphudEnvelope(ApphudResponseModel):
    data: ApphudData
    errors: object = None
