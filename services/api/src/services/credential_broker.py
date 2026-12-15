from ..errors.credential_broker import (
    AccountAuthenticationRequired,
    CredentialBrokerUnavailable,
    CredentialClaimDenied,
)
from ..errors.registry import RegistryError
from ..types.dataclasses.credential_broker import BoundCredential, CredentialClaim, CredentialGrant
from ..types.dataclasses.credentials import ProviderSecrets
from ..types.dataclasses.registry import ServiceIdentity
from ..types.enums.credential_broker import CredentialPhase
from ..types.enums.providers import ProviderAuthType
from ..types.protocols.credential_broker import CredentialClaimRepository, LiveLeaseLookup
from .credentials import CredentialCipher


class CredentialBroker:
    """Internal API-key grant only. Claim acquisition and transport are separate.

    Password/OAuth credentials require a dedicated account authentication claim;
    they must never be returned by the generation credential path.
    """

    def __init__(
        self,
        *,
        claims: CredentialClaimRepository,
        leases: LiveLeaseLookup,
        cipher: CredentialCipher | None,
    ) -> None:
        self._claims = claims
        self._leases = leases
        self._cipher = cipher

    async def _check_lease(
        self, *, identity: ServiceIdentity, claim: CredentialClaim, binding: BoundCredential
    ) -> None:
        try:
            lease = await self._leases.get_live(identity=identity, instance_id=claim.instance_id)
        except RegistryError:
            raise CredentialBrokerUnavailable() from None
        if (
            lease is None
            or lease.service_id != identity.id
            or lease.provider != identity.provider
            or lease.instance_id != claim.instance_id
            or lease.auth_version != identity.auth_version
            or lease.manifest_version != binding.manifest_version
            or lease.manifest_digest != binding.manifest_digest
            or (
                claim.phase in (CredentialPhase.SUBMIT, CredentialPhase.MEDIA)
                and (not lease.ready or lease.draining)
            )
        ):
            raise CredentialClaimDenied()

    async def issue(self, *, identity: ServiceIdentity, claim: CredentialClaim) -> CredentialGrant:
        binding = await self._claims.authorize(identity=identity, claim=claim)
        if binding is None:
            raise CredentialClaimDenied()
        await self._check_lease(identity=identity, claim=claim, binding=binding)
        scope = binding.envelope.scope
        if scope.auth_type != ProviderAuthType.API_KEY:
            raise AccountAuthenticationRequired()
        if self._cipher is None:
            raise CredentialBrokerUnavailable()
        try:
            secrets = await self._cipher.decrypt(credential=binding.envelope)
        except Exception:
            # KMS errors, invalid tags and malformed payloads never escape the
            # secret boundary. No plaintext fallback, including on key loss.
            raise CredentialBrokerUnavailable() from None
        if secrets.api_key is None or not secrets.api_key.get_secret_value():
            raise CredentialBrokerUnavailable()
        # Do not hold SQL locks across KMS calls. Recheck after decrypt and audit
        # before returning; the worker must also revalidate before upstream I/O.
        if not await self._claims.confirm(identity=identity, claim=claim, expected=binding):
            raise CredentialClaimDenied()
        await self._check_lease(identity=identity, claim=claim, binding=binding)
        return CredentialGrant(
            account_id=scope.account_id,
            credential_version=scope.version,
            secrets=ProviderSecrets(api_key=secrets.api_key),
        )
