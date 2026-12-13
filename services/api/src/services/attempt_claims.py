from uuid import UUID

from ai_types.dtos.v1.attempts import SubmitIntentRequest, SubmitIntentResponse
from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.enums.claims import ClaimDisposition

from ..errors.attempt_claims import AttemptClaimUnavailable, SubmitIntentDenied
from ..errors.registry import RegistryError
from ..types.dataclasses.registry import ServiceIdentity
from ..types.protocols.attempt_claims import AttemptClaimRepository, SubmitIntentRepository
from ..types.protocols.credential_broker import LiveLeaseLookup


class AttemptClaimService:
    """Internal durable handoff. Does not authorize upstream submission."""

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


class SubmitIntentService:
    def __init__(self, *, repository: SubmitIntentRepository, leases: LiveLeaseLookup) -> None:
        self._repository = repository
        self._leases = leases

    async def begin(self, *, identity: ServiceIdentity, request: SubmitIntentRequest) -> SubmitIntentResponse:
        try:
            lease = await self._leases.get_live(identity=identity, instance_id=request.instance_id)
        except RegistryError:
            raise AttemptClaimUnavailable() from None
        if (lease is None or not lease.ready or lease.draining or lease.instance_id != request.instance_id
                or lease.provider != identity.provider or lease.service_id != identity.id
                or lease.auth_version != identity.auth_version):
            raise SubmitIntentDenied()
        key = await self._repository.begin(identity=identity, lease=lease, request=request)
        # A lost lease after commit deliberately prevents the grant. Recovery
        # treats the resulting submitting attempt as ambiguous, never replays it.
        try:
            current = await self._leases.get_live(identity=identity, instance_id=request.instance_id)
        except RegistryError:
            raise AttemptClaimUnavailable() from None
        if current != lease:
            raise SubmitIntentDenied()
        return SubmitIntentResponse(external_idempotency_key=key)
