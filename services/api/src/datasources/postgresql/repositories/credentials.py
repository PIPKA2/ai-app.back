from sqlalchemy.ext.asyncio import AsyncSession

from ....types.dataclasses.credentials import EncryptedCredential
from ..models.security import ProviderCredentialModel


class ProviderCredentialRepository:
    """Persistence accepts only encrypted envelopes, never plaintext credentials."""

    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def add(self, *, credential: EncryptedCredential) -> None:
        scope = credential.scope
        self._session.add(
            ProviderCredentialModel(
                id=scope.id,
                account_id=scope.account_id,
                purpose=scope.purpose,
                auth_type=scope.auth_type,
                version=scope.version,
                ciphertext=credential.ciphertext,
                nonce=credential.nonce,
                wrapped_dek=credential.wrapped_dek,
                kek_id=credential.kek_id,
                status="active",
            )
        )
