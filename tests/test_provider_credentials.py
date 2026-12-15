from dataclasses import replace
from secrets import token_bytes
from unittest.mock import Mock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.repositories.credentials import ProviderCredentialRepository
from ai_api.errors.security import CredentialIntegrityError
from ai_api.services.credentials import CredentialCipher, LocalKeyEncryptionProvider
from ai_api.types.dataclasses.credentials import CredentialScope, ProviderSecrets
from pydantic import SecretStr


@pytest.mark.asyncio
async def test_envelope_roundtrip_integrity_and_encrypted_persistence() -> None:
    cipher = CredentialCipher(
        keys=LocalKeyEncryptionProvider(key_id="fixture", key=token_bytes(32))
    )
    scope = CredentialScope(
        id=uuid4(), account_id=uuid4(), purpose="generation", auth_type="password", version=1
    )
    secret = ProviderSecrets(
        username=SecretStr("fixture-login"), password=SecretStr("fixture-password")
    )
    envelope = await cipher.encrypt(scope=scope, secrets=secret)
    another = await cipher.encrypt(scope=scope, secrets=secret)
    assert envelope.ciphertext != another.ciphertext
    assert envelope.wrapped_dek != another.wrapped_dek
    assert b"fixture-password" not in envelope.ciphertext
    assert b"fixture-login" not in envelope.ciphertext
    assert (await cipher.decrypt(credential=envelope)) == secret
    assert "fixture-password" not in repr(secret)
    for tampered in (
        replace(envelope, scope=replace(scope, account_id=uuid4())),
        replace(envelope, scope=replace(scope, version=2)),
        replace(
            envelope, ciphertext=envelope.ciphertext[:-1] + bytes([envelope.ciphertext[-1] ^ 1])
        ),
    ):
        with pytest.raises(CredentialIntegrityError):
            await cipher.decrypt(credential=tampered)
    session = Mock()
    await ProviderCredentialRepository(session=session).add(credential=envelope)
    row = session.add.call_args.args[0]
    assert row.ciphertext == envelope.ciphertext
    assert row.wrapped_dek == envelope.wrapped_dek
    assert not hasattr(row, "password") and not hasattr(row, "username")
