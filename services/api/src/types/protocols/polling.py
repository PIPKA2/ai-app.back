from typing import Protocol

from ai_types.dtos.v1.polling import PollClaim, PollReceiptRequest
from ai_types.dtos.v1.registry import InstanceLease

from ..dataclasses.registry import ServiceIdentity


class PollRepository(Protocol):
    async def claim(
        self, *, identity: ServiceIdentity, lease: InstanceLease
    ) -> PollClaim | None: ...

    async def record(
        self, *, identity: ServiceIdentity, lease: InstanceLease, request: PollReceiptRequest
    ) -> bool: ...
