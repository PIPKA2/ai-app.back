from dataclasses import replace
from decimal import Decimal
from secrets import token_bytes
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from ai_api.errors.identity import PermissionDenied
from ai_api.errors.provider_accounts import InvalidProviderAccount, ProviderAccountUnavailable
from ai_api.services.credentials import CredentialCipher, LocalKeyEncryptionProvider
from ai_api.services.provider_admin import ProviderAdminService
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.credentials import ProviderSecrets
from ai_api.types.dataclasses.providers import ProviderAccountSnapshot, ProviderImportItem
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.enums.providers import ProviderAccountStatus, ProviderAuthType
from pydantic import SecretStr


def actor() -> AuthenticatedUser:
    user = UserAccount(id=uuid4(), email="test@example.invalid", role="admin", status="active")
    return AuthenticatedUser(
        user=user, session=SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0)
    )


@pytest.mark.asyncio
async def test_create_and_rotate_only_pass_encrypted_envelopes() -> None:
    repository = AsyncMock()
    cipher = CredentialCipher(keys=LocalKeyEncryptionProvider(key_id="test", key=token_bytes(32)))
    service = ProviderAdminService(accounts=repository, cipher=cipher)
    secrets = ProviderSecrets(
        username=SecretStr("fixture-login"), password=SecretStr("fixture-password")
    )
    admin = actor()
    snapshot = ProviderAccountSnapshot(
        id=uuid4(),
        provider_id=uuid4(),
        label="fixture",
        status="pending",
        balance=None,
        reserved_balance=Decimal(0),
        balance_unit=None,
        max_concurrent_tasks=1,
        active_tasks=0,
    )
    repository.create.return_value = snapshot
    result = await service.create(
        actor=admin,
        provider="mock",
        label="fixture",
        max_concurrent_tasks=1,
        auth_type=ProviderAuthType.PASSWORD,
        secrets=secrets,
    )
    assert result == snapshot
    payload = repository.create.await_args.kwargs
    assert "secrets" not in payload
    envelope = payload["credential"]
    assert b"fixture-password" not in envelope.ciphertext
    assert b"fixture-login" not in envelope.ciphertext
    assert envelope.scope.version == 1
    assert await cipher.decrypt(credential=envelope) == secrets
    repository.next_version.return_value = 2
    repository.rotate.return_value = 2
    assert (
        await service.rotate(
            actor=admin,
            account_id=snapshot.id,
            auth_type=ProviderAuthType.PASSWORD,
            secrets=secrets,
        )
        == 2
    )
    rotated = repository.rotate.await_args.kwargs["credential"]
    assert rotated.scope.version == 2 and rotated.scope.account_id == snapshot.id
    assert await cipher.decrypt(credential=rotated) == secrets


@pytest.mark.asyncio
async def test_fail_closed_without_kms_and_disallow_unverified_activation() -> None:
    repository = AsyncMock()
    service = ProviderAdminService(accounts=repository, cipher=None)
    admin = actor()
    secrets = ProviderSecrets(api_key=SecretStr("fixture-key"))
    kwargs = dict(
        provider="mock",
        label="fixture",
        max_concurrent_tasks=1,
        auth_type=ProviderAuthType.API_KEY,
        secrets=secrets,
    )
    with pytest.raises(ProviderAccountUnavailable):
        await service.create(actor=admin, **kwargs)
    with pytest.raises(InvalidProviderAccount):
        await service.create(actor=admin, **{**kwargs, "auth_type": ProviderAuthType.PASSWORD})
    with pytest.raises(PermissionDenied):
        await service.create(actor=replace(admin, user=replace(admin.user, role="user")), **kwargs)
    with pytest.raises(InvalidProviderAccount):
        await service.set_status(
            actor=admin, account_id=uuid4(), status=ProviderAccountStatus.ACTIVE
        )
    repository.create.assert_not_awaited()
    repository.set_status.assert_not_awaited()
    account_id, model_id = uuid4(), uuid4()
    await service.set_status(
        actor=admin, account_id=account_id, status=ProviderAccountStatus.DISABLED
    )
    repository.set_status.assert_awaited_once_with(
        actor=admin, account_id=account_id, status=ProviderAccountStatus.DISABLED
    )
    await service.set_model_access(
        actor=admin, account_id=account_id, provider_model_id=model_id, enabled=True
    )
    repository.set_model_access.assert_awaited_once_with(
        actor=admin, account_id=account_id, provider_model_id=model_id, enabled=True
    )


@pytest.mark.asyncio
async def test_bulk_import_dry_run_and_partial_success() -> None:
    repository = AsyncMock()
    repository.existing_labels.return_value = frozenset({"existing"})
    repository.create.return_value.id = uuid4()
    cipher = CredentialCipher(keys=LocalKeyEncryptionProvider(key_id="test", key=token_bytes(32)))
    service = ProviderAdminService(accounts=repository, cipher=cipher)
    valid = ProviderImportItem(
        label="new", max_concurrent_tasks=2, auth_type=ProviderAuthType.API_KEY,
        secrets=ProviderSecrets(api_key=SecretStr("fixture-key")),
    )
    items = (
        valid, replace(valid, label="existing"),
        replace(valid, label="duplicate"), replace(valid, label="duplicate"),
        replace(valid, label="invalid", secrets=ProviderSecrets()),
    )
    kwargs = dict(actor=actor(), provider="mock", items=items)
    dry = await service.import_accounts(**kwargs, dry_run=True)
    assert [row.status for row in dry] == ["valid", "conflict", "conflict", "conflict", "invalid"]
    assert all(row.account_id is None for row in dry)
    repository.create.assert_not_awaited()
    created = await service.import_accounts(**kwargs, dry_run=False)
    assert [row.status for row in created] == [
        "created", "conflict", "conflict", "conflict", "invalid"
    ]
    repository.create.assert_awaited_once()
    assert created[0].account_id == repository.create.return_value.id
    assert b"fixture-key" not in repository.create.await_args.kwargs["credential"].ciphertext
