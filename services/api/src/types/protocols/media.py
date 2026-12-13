from typing import Protocol

from ai_types.dtos.v1.media import MediaClaim
from ai_types.dtos.v1.registry import InstanceLease

from ..dataclasses.registry import ServiceIdentity


class MediaClaimRepository(Protocol):
    async def claim(self, *, identity: ServiceIdentity, lease: InstanceLease) -> MediaClaim | None: ...
