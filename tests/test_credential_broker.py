from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.redis.repositories.registry import RedisInstanceRegistry
from ai_api.errors.credential_broker import (
    AccountAuthenticationRequired,
    CredentialBrokerUnavailable,
    CredentialClaimDenied,
)
from ai_api.errors.registry import RegistryUnavailable
from ai_api.services.credential_broker import CredentialBroker
from ai_api.services.credentials import CredentialCipher, LocalKeyEncryptionProvider
from ai_api.types.dataclasses.credential_broker import BoundCredential, CredentialClaim
from ai_api.types.dataclasses.credentials import CredentialScope, ProviderSecrets
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_api.types.enums.credential_broker import CredentialPhase
from ai_types.dtos.v1.registry import InstanceLease
from pydantic import SecretStr
from sqlalchemy.dialects.postgresql import dialect


async def fixture(*, auth_type="api_key", phase=CredentialPhase.SUBMIT):
    identity = ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider="mock", auth_version=2)
    claim = CredentialClaim(attempt_id=uuid4(), instance_id=uuid4(), fence=3, phase=phase)
    scope = CredentialScope(
        id=uuid4(), account_id=uuid4(), purpose="generation", auth_type=auth_type, version=5
    )
    cipher = CredentialCipher(keys=LocalKeyEncryptionProvider(key_id="fixture", key=b"\x01" * 32))
    secrets = (
        ProviderSecrets(api_key=SecretStr("fixture-provider-key"))
        if auth_type == "api_key"
        else ProviderSecrets(
            username=SecretStr("fixture-login"), password=SecretStr("fixture-pass")
        )
    )
    envelope = await cipher.encrypt(scope=scope, secrets=secrets)
    binding = BoundCredential(envelope=envelope, manifest_version=1, manifest_digest="a" * 64)
    lease = InstanceLease(
        instance_id=claim.instance_id,
        service_id=identity.id,
        provider=identity.provider,
        auth_version=identity.auth_version,
        adapter_version="1.0",
        manifest_version=binding.manifest_version,
        manifest_digest=binding.manifest_digest,
        ready=True,
    )
    claims = MagicMock()
    claims.authorize = AsyncMock(return_value=binding)
    claims.confirm = AsyncMock(return_value=True)
    leases = MagicMock()
    leases.get_live = AsyncMock(return_value=lease)
    return identity, claim, binding, lease, claims, leases, cipher


@pytest.mark.asyncio
async def test_grant_is_minimal_audited_and_rechecked():
    identity, claim, binding, lease, claims, leases, cipher = await fixture()
    broker = CredentialBroker(claims=claims, leases=leases, cipher=cipher)
    grant = await broker.issue(identity=identity, claim=claim)
    assert grant.account_id == binding.envelope.scope.account_id
    assert grant.credential_version == 5
    assert grant.secrets.api_key.get_secret_value() == "fixture-provider-key"
    assert grant.secrets.password is None and grant.secrets.username is None
    assert "fixture-provider-key" not in repr(grant)
    claims.confirm.assert_awaited_once_with(identity=identity, claim=claim, expected=binding)
    assert leases.get_live.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("auth_version", 1),
        ("service_id", uuid4()),
        ("provider", "other"),
        ("instance_id", uuid4()),
        ("manifest_digest", "b" * 64),
        ("manifest_version", 2),
        ("ready", False),
    ],
)
async def test_wrong_live_binding_never_decrypts(field, value):
    identity, claim, binding, lease, claims, leases, cipher = await fixture()
    leases.get_live.return_value = lease.model_copy(update={field: value})
    cipher.decrypt = AsyncMock(side_effect=AssertionError("must not decrypt"))
    with pytest.raises(CredentialClaimDenied):
        await CredentialBroker(claims=claims, leases=leases, cipher=cipher).issue(
            identity=identity, claim=claim
        )
    cipher.decrypt.assert_not_awaited()
    claims.confirm.assert_not_awaited()


@pytest.mark.asyncio
async def test_revoked_claim_or_expired_lease_during_kms_call_denies():
    identity, claim, binding, lease, claims, leases, cipher = await fixture()
    broker = CredentialBroker(claims=claims, leases=leases, cipher=cipher)
    claims.confirm.return_value = False
    with pytest.raises(CredentialClaimDenied):
        await broker.issue(identity=identity, claim=claim)
    claims.confirm.return_value = True
    leases.get_live.side_effect = [lease, None]
    with pytest.raises(CredentialClaimDenied):
        await broker.issue(identity=identity, claim=claim)


@pytest.mark.asyncio
async def test_no_claim_or_missing_kek_and_password_fail_closed():
    identity, claim, binding, lease, claims, leases, cipher = await fixture()
    claims.authorize.return_value = None
    with pytest.raises(CredentialClaimDenied):
        await CredentialBroker(claims=claims, leases=leases, cipher=cipher).issue(
            identity=identity, claim=claim
        )
    leases.get_live.assert_not_awaited()
    claims.authorize.return_value = binding
    with pytest.raises(CredentialBrokerUnavailable):
        await CredentialBroker(claims=claims, leases=leases, cipher=None).issue(
            identity=identity, claim=claim
        )
    identity, claim, binding, lease, claims, leases, cipher = await fixture(auth_type="password")
    cipher.decrypt = AsyncMock(side_effect=AssertionError("must not decrypt"))
    with pytest.raises(AccountAuthenticationRequired):
        await CredentialBroker(claims=claims, leases=leases, cipher=cipher).issue(
            identity=identity, claim=claim
        )
    cipher.decrypt.assert_not_awaited()


@pytest.mark.asyncio
async def test_draining_worker_can_poll_but_not_submit():
    identity, claim, binding, lease, claims, leases, cipher = await fixture(
        phase=CredentialPhase.POLL
    )
    leases.get_live.return_value = lease.model_copy(update={"ready": False, "draining": True})
    broker = CredentialBroker(claims=claims, leases=leases, cipher=cipher)
    assert (await broker.issue(identity=identity, claim=claim)).credential_version == 5
    with pytest.raises(CredentialClaimDenied):
        await broker.issue(identity=identity, claim=replace(claim, phase=CredentialPhase.SUBMIT))
    with pytest.raises(CredentialClaimDenied):
        await broker.issue(identity=identity, claim=replace(claim, phase=CredentialPhase.MEDIA))


@pytest.mark.asyncio
async def test_redis_live_lookup_checks_exact_instance_and_auth_version():
    identity, claim, binding, lease, claims, leases, cipher = await fixture()
    redis = MagicMock()
    redis.get = AsyncMock(return_value=lease.model_dump_json().encode())
    store = RedisInstanceRegistry(redis_runtime=redis)
    assert await store.get_live(identity=identity, instance_id=claim.instance_id) == lease
    assert redis.get.await_args.args == (f"registry:v1:instances:mock:{claim.instance_id}",)
    assert (
        await store.get_live(
            identity=replace(identity, auth_version=3), instance_id=claim.instance_id
        )
        is None
    )
    redis.get.return_value = b"broken"
    with pytest.raises(RegistryUnavailable):
        await store.get_live(identity=identity, instance_id=claim.instance_id)


def test_credential_query_binds_claim_not_caller_account_and_checks_phase():
    stmt = queries.AUTHORIZE_ATTEMPT_CREDENTIAL.compile(dialect=dialect())
    assert set(stmt.params) == {
        "attempt_id",
        "provider_id",
        "provider",
        "service_id",
        "auth_version",
        "instance_id",
        "fence",
        "phase",
    }
    sql = str(stmt)
    for fragment in (
        "c.id = a.credential_id",
        "c.account_id = a.account_id",
        "a.worker_service_id",
        "a.worker_auth_version",
        "a.fence",
        "a.lease_expires_at > clock_timestamp()",
        "res.status = 'held'",
        "a.status = 'submitting'",
        "a.external_task_id IS NULL",
        "c.status = 'active'",
        "c.status IN ('active', 'retiring')",
        "FOR SHARE OF",
    ):
        assert fragment in sql
    # Immutable manifests have SELECT/INSERT permissions only; no row lock on them.
    assert "manifest" not in sql.split("FOR SHARE OF")[1]
