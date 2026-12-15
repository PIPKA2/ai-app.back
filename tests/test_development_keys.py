from dataclasses import replace
from uuid import uuid4

import pytest
from ai_api.config.credential_keys import DevelopmentKeyOptions
from ai_api.errors.security import CredentialIntegrityError
from ai_api.services.credentials import CredentialCipher, LocalKeyRingProvider
from ai_api.types.dataclasses.credentials import CredentialScope, ProviderSecrets
from pydantic import SecretStr, ValidationError


@pytest.mark.asyncio
async def test_old_credentials_remain_readable_after_rotation():
    scope = CredentialScope(
        id=uuid4(), account_id=uuid4(), purpose="generation", auth_type="api_key", version=1
    )
    old = CredentialCipher(keys=LocalKeyRingProvider(active_key_id="v1", keys={"v1": b"a" * 32}))
    encrypted = await old.encrypt(
        scope=scope, secrets=ProviderSecrets(api_key=SecretStr("fixture"))
    )
    rotated = CredentialCipher(
        keys=LocalKeyRingProvider(active_key_id="v2", keys={"v1": b"a" * 32, "v2": b"b" * 32})
    )
    assert (await rotated.decrypt(credential=encrypted)).api_key.get_secret_value() == "fixture"
    fresh = await rotated.encrypt(
        scope=scope, secrets=ProviderSecrets(api_key=SecretStr("fixture"))
    )
    assert encrypted.kek_id == "v1"
    assert fresh.kek_id == "v2"
    with pytest.raises(CredentialIntegrityError):
        await old.decrypt(credential=fresh)
    with pytest.raises(CredentialIntegrityError):
        await rotated.decrypt(credential=replace(encrypted, kek_id="v2"))
    with pytest.raises(CredentialIntegrityError):
        await rotated.decrypt(
            credential=replace(encrypted, scope=replace(scope, account_id=uuid4()))
        )


@pytest.mark.parametrize(
    "data",
    [
        {"enabled": False, "active_key_id": "v1", "keys": {"v1": "aa" * 32}},
        {"enabled": True, "active_key_id": "missing", "keys": {"v1": "aa" * 32}},
        {"enabled": True, "active_key_id": "v1", "keys": {"v1": "short"}},
        {"enabled": True, "active_key_id": "v1", "keys": {"v1": "aa" * 32, "v2": "AA" * 32}},
    ],
)
def test_invalid_settings_fail_closed(data):
    with pytest.raises(ValidationError):
        DevelopmentKeyOptions.model_validate(data)


def test_valid_settings_mask_key_material():
    options = DevelopmentKeyOptions(
        enabled=True, active_key_id="v1", keys={"v1": SecretStr("aa" * 32)}
    )
    assert "aa" * 32 not in repr(options)
    assert options.build().key_id == "v1"
