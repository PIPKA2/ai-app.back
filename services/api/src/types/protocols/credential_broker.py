from typing import Protocol
from uuid import UUID

from ai_types.dtos.v1.registry import InstanceLease

from ..dataclasses.credential_broker import BoundCredential, CredentialClaim
from ..dataclasses.registry import ServiceIdentity


class CredentialClaimRepository(Protocol):
    async def authorize(self, *, identity: ServiceIdentity,
                        claim: CredentialClaim) -> BoundCredential | None: ...

    async def confirm(self, *, identity: ServiceIdentity, claim: CredentialClaim,
                      expected: BoundCredential) -> bool: ...


class LiveLeaseLookup(Protocol):
    async def get_live(self, *, identity: ServiceIdentity,
                       instance_id: UUID) -> InstanceLease | None: ...
