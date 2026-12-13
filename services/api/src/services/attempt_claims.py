from uuid import UUID

from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.enums.claims import ClaimDisposition

from ..errors.attempt_claims import AttemptClaimUnavailable
from ..errors.registry import RegistryError
from ..types.dataclasses.registry import ServiceIdentity
from ..types.protocols.attempt_claims import AttemptClaimRepository
from ..types.protocols.credential_broker import LiveLeaseLookup


class AttemptClaimService:
    """Internal durable handoff. Not exposed until submit-intent recovery exists."""

    def __init__(self, *, repository: AttemptClaimRepository, leases: LiveLeaseLookup) -> None:
        self._repository = repository
        self._leases = leases

    async def accept(self, *, identity: ServiceIdentity, instance_id: UUID,
                     command: SubmitCommand) -> ClaimDisposition:
        if command.provider != identity.provider or command.correlation_id != command.generation_id:
            return ClaimDisposition.REJECT
        try:
            lease = await self._leases.get_live(identity=identity, instance_id=instance_id)
        except RegistryError:
            raise AttemptClaimUnavailable() from None
        if (lease is None or not lease.ready or lease.draining or lease.instance_id != instance_id
                or lease.provider != identity.provider or lease.service_id != identity.id
                or lease.auth_version != identity.auth_version):
            return ClaimDisposition.RETRY
        # Redis cannot participate in the PG transaction. Claim records ownership,
        # and submit intent/credential grant must recheck live state before I/O.
        return await self._repository.claim(identity=identity, lease=lease, command=command)
