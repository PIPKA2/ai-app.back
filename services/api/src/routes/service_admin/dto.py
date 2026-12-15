from typing import Annotated
from uuid import UUID

from ai_types.interfaces import BModel
from pydantic import Field, StringConstraints

from ...types.dataclasses.service_auth import ProvisionedService


class ProvisionRequest(BModel):
    name: Annotated[
        str,
        StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"),
    ]


class ProvisionResponse(BModel):
    service_id: UUID
    provider: str
    auth_version: int
    bootstrap_secret: str = Field(repr=False)

    @classmethod
    def from_service(cls, value: ProvisionedService) -> "ProvisionResponse":
        return cls(
            service_id=value.identity.id,
            provider=value.identity.provider,
            auth_version=value.identity.auth_version,
            bootstrap_secret=value.bootstrap_secret,
        )


class ServiceStatusRequest(BModel):
    enabled: bool = Field(strict=True)
