from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.credential_broker import CredentialBrokerUnavailable
from ....types.dataclasses.credential_broker import BoundCredential, CredentialClaim
from ....types.dataclasses.credentials import CredentialScope, EncryptedCredential
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries


class PostgreSQLCredentialClaims:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    @staticmethod
    async def _read(
        session: AsyncSession, *, identity: ServiceIdentity, claim: CredentialClaim
    ) -> BoundCredential | None:
        row = (
            (
                await session.execute(
                    queries.AUTHORIZE_ATTEMPT_CREDENTIAL,
                    {
                        "attempt_id": claim.attempt_id,
                        "provider_id": identity.provider_id,
                        "provider": identity.provider,
                        "service_id": identity.id,
                        "auth_version": identity.auth_version,
                        "instance_id": str(claim.instance_id),
                        "fence": claim.fence,
                        "phase": claim.phase.value,
                    },
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return BoundCredential(
            envelope=EncryptedCredential(
                scope=CredentialScope(
                    id=row["id"],
                    account_id=row["account_id"],
                    purpose=row["purpose"],
                    auth_type=row["auth_type"],
                    version=row["version"],
                ),
                ciphertext=row["ciphertext"],
                nonce=row["nonce"],
                wrapped_dek=row["wrapped_dek"],
                kek_id=row["kek_id"],
            ),
            manifest_version=row["manifest_version"],
            manifest_digest=row["manifest_digest"],
        )

    @staticmethod
    async def _audit(
        session: AsyncSession,
        *,
        identity: ServiceIdentity,
        claim: CredentialClaim,
        binding: BoundCredential,
        action: str,
    ) -> None:
        await session.execute(
            queries.AUDIT_ATTEMPT_CREDENTIAL,
            {
                "id": uuid4(),
                "actor": str(identity.id),
                "attempt": str(claim.attempt_id),
                "action": action,
                "metadata": {
                    "instance_id": str(claim.instance_id),
                    "fence": claim.fence,
                    "phase": claim.phase.value,
                    "credential_id": str(binding.envelope.scope.id),
                    "credential_version": binding.envelope.scope.version,
                },
            },
        )

    async def authorize(
        self, *, identity: ServiceIdentity, claim: CredentialClaim
    ) -> BoundCredential | None:
        try:
            async with self._sessions.transaction() as session:
                binding = await self._read(session, identity=identity, claim=claim)
                if binding is not None:
                    await self._audit(
                        session,
                        identity=identity,
                        claim=claim,
                        binding=binding,
                        action="credential.claim_checked",
                    )
                return binding
        except SQLAlchemyError:
            raise CredentialBrokerUnavailable() from None

    async def confirm(
        self, *, identity: ServiceIdentity, claim: CredentialClaim, expected: BoundCredential
    ) -> bool:
        try:
            async with self._sessions.transaction() as session:
                if await self._read(session, identity=identity, claim=claim) != expected:
                    return False
                # Audit authorization, not actual network delivery. No secrets or
                # decrypted fields appear in audit metadata.
                await self._audit(
                    session,
                    identity=identity,
                    claim=claim,
                    binding=expected,
                    action="credential.authorize",
                )
                return True
        except SQLAlchemyError:
            raise CredentialBrokerUnavailable() from None
