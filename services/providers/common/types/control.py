from typing import Literal
from uuid import UUID

from pydantic import Field, SecretStr

from ai_types.schemas.base import Contract


class ServiceTokens(Contract):
    access_token: SecretStr = Field(min_length=47, max_length=47)
    refresh_token: SecretStr = Field(min_length=47, max_length=47)
    token_type: Literal['Bearer']
    expires_in: int = Field(gt=0, le=300)
    refresh_expires_in: int = Field(gt=0, le=3600)


class UnregisterInstance(Contract):
    instance_id: UUID
