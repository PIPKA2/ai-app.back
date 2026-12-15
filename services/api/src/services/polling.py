from uuid import UUID

from ai_types.dtos.v1.polling import (
    PollClaimRequest,
    PollClaimResponse,
    PollReceiptRequest,
    PollReceiptResponse,
)
from ai_types.dtos.v1.registry import InstanceLease

from ..errors.attempt_claims import AttemptClaimUnavailable, PollClaimDenied, PollReceiptDenied
from ..errors.registry import RegistryError
from ..types.dataclasses.registry import ServiceIdentity
from ..types.protocols.credential_broker import LiveLeaseLookup
from ..types.protocols.polling import PollRepository


class PollService:
    def __init__(self, *, repository: PollRepository, leases: LiveLeaseLookup) -> None:
        self._repository = repository
        self._leases = leases

    async def _lease(self, *, identity: ServiceIdentity, instance_id: UUID) -> InstanceLease | None:
        try:
            lease = await self._leases.get_live(identity=identity, instance_id=instance_id)
        except RegistryError:
            raise AttemptClaimUnavailable() from None
        if (
            lease is None
            or lease.instance_id != instance_id
            or lease.provider != identity.provider
            or lease.service_id != identity.id
            or lease.auth_version != identity.auth_version
        ):
            return None
        return lease

    async def claim(
        self, *, identity: ServiceIdentity, request: PollClaimRequest
    ) -> PollClaimResponse:
        lease = await self._lease(identity=identity, instance_id=request.instance_id)
        if lease is None or not lease.ready or lease.draining:
            raise PollClaimDenied()
        claim = await self._repository.claim(identity=identity, lease=lease)
        if (
            claim is not None
            and await self._lease(identity=identity, instance_id=request.instance_id) != lease
        ):
            raise PollClaimDenied()
        return PollClaimResponse(claim=claim)

    async def record(
        self, *, identity: ServiceIdentity, request: PollReceiptRequest
    ) -> PollReceiptResponse:
        lease = await self._lease(identity=identity, instance_id=request.instance_id)
        if lease is None:
            raise PollReceiptDenied()
        return PollReceiptResponse(
            recorded=await self._repository.record(identity=identity, lease=lease, request=request)
        )
