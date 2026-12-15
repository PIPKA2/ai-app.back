from uuid import UUID

from ai_types.dtos.v1.media import MediaClaimRequest, MediaClaimResponse
from ai_types.dtos.v1.registry import InstanceLease

from ..errors.attempt_claims import AttemptClaimUnavailable, MediaClaimDenied
from ..errors.registry import RegistryError
from ..types.dataclasses.registry import ServiceIdentity
from ..types.protocols.credential_broker import LiveLeaseLookup
from ..types.protocols.media import MediaClaimRepository


async def require_media_lease(
    *, leases: LiveLeaseLookup, identity: ServiceIdentity, instance_id: UUID
) -> InstanceLease:
    try:
        lease = await leases.get_live(identity=identity, instance_id=instance_id)
    except RegistryError:
        raise AttemptClaimUnavailable() from None
    if (
        lease is None
        or lease.instance_id != instance_id
        or lease.service_id != identity.id
        or lease.provider != identity.provider
        or lease.auth_version != identity.auth_version
        or not lease.ready
        or lease.draining
    ):
        raise MediaClaimDenied()
    return lease


class MediaClaimService:
    def __init__(self, *, repository: MediaClaimRepository, leases: LiveLeaseLookup) -> None:
        self._repository = repository
        self._leases = leases

    async def claim(
        self, *, identity: ServiceIdentity, request: MediaClaimRequest
    ) -> MediaClaimResponse:
        lease = await require_media_lease(
            leases=self._leases, identity=identity, instance_id=request.instance_id
        )
        claim = await self._repository.claim(identity=identity, lease=lease)
        if claim is not None:
            current = await require_media_lease(
                leases=self._leases, identity=identity, instance_id=request.instance_id
            )
            if current != lease or claim.instance_id != lease.instance_id:
                raise MediaClaimDenied()
        return MediaClaimResponse(claim=claim)
