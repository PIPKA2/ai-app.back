from typing import Protocol

from ai_types.dtos.v1.attempts import SubmitIntentRequest, SubmitReceiptRequest
from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.dtos.v1.registry import InstanceLease
from ai_types.enums.claims import ClaimDisposition

from ..dataclasses.registry import ServiceIdentity


class AttemptClaimRepository(Protocol):
    async def claim(self, *, identity: ServiceIdentity, lease: InstanceLease,
                    command: SubmitCommand) -> ClaimDisposition: ...


class SubmitIntentRepository(Protocol):
    async def begin(self, *, identity: ServiceIdentity, lease: InstanceLease,
                    request: SubmitIntentRequest) -> str: ...

    async def quarantine_expired(self, *, limit: int) -> int: ...


class SubmitReceiptRepository(Protocol):
    async def record(self, *, identity: ServiceIdentity, lease: InstanceLease,
                     request: SubmitReceiptRequest) -> bool: ...
