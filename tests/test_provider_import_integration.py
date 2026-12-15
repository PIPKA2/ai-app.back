"""Disposable PG acceptance of bulk import, credential persistence and disable."""

import os
from secrets import token_bytes
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.repositories.provider_admin import ProviderAdminRepository
from ai_api.errors.provider_accounts import ProviderAccountConflict
from ai_api.services.credentials import CredentialCipher, LocalKeyEncryptionProvider
from ai_api.services.provider_admin import ProviderAdminService
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.credentials import ProviderSecrets
from ai_api.types.dataclasses.providers import ProviderImportItem
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.enums.providers import ProviderAccountStatus, ProviderAuthType
from pydantic import SecretStr
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_BILLING_DATABASE_URL"), reason="disposable PG not configured"
)
async def test_import_and_disable_one_hundred_accounts():
    engine = create_async_engine(os.environ["TEST_BILLING_DATABASE_URL"])
    core = create_async_engine(URL.create(
        "postgresql+asyncpg",
        username=os.environ["POSTGRES_CORE_USER"],
        password=os.environ["POSTGRES_CORE_PASSWORD"],
        host=os.environ["POSTGRES_HOST"],
        database=os.environ["POSTGRES_DB"],
    ))
    user, provider = uuid4(), uuid4()
    slug = f"import-{provider.hex}"
    email = f"{user}@example.test"
    actor = AuthenticatedUser(
        user=UserAccount(id=user, email=email, role="admin", status="active"),
        session=SessionIdentity(user_id=user, session_id=uuid4(), auth_version=0),
    )
    service = ProviderAdminService(
        accounts=ProviderAdminRepository(sessions=PostgreSQLSessionFactory(engine=core)),
        cipher=CredentialCipher(
            keys=LocalKeyEncryptionProvider(key_id="import-fixture", key=token_bytes(32))
        ),
    )
    items = tuple(
        ProviderImportItem(
            label=f"fixture-{i}", max_concurrent_tasks=2,
            auth_type=ProviderAuthType.API_KEY,
            secrets=ProviderSecrets(api_key=SecretStr(f"fixture-secret-{i}")),
        )
        for i in range(100)
    )
    params = {"provider": provider, "slug": slug, "user": user, "email": email}
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO identity.user_accounts(id,email,role) "
                     "VALUES (:user,:email,'admin')"),
                params,
            )
            await conn.execute(
                text("INSERT INTO providers.providers(id,slug,display_name) "
                     "VALUES (:provider,:slug,'Fixture')"),
                params,
            )
        dry = await service.import_accounts(actor=actor, provider=slug, items=items, dry_run=True)
        assert len(dry) == 100 and all(row.status == "valid" for row in dry)
        assert await service.list_accounts(actor=actor, provider=slug, after=None, limit=100) == ()
        applied = await service.import_accounts(
            actor=actor, provider=slug, items=items, dry_run=False
        )
        assert len(applied) == 100 and all(row.status == "created" for row in applied)
        repeated = await service.import_accounts(
            actor=actor, provider=slug, items=items, dry_run=False
        )
        assert all(row.status == "conflict" for row in repeated)
        accounts = await service.list_accounts(actor=actor, provider=slug, after=None, limit=100)
        assert len(accounts) == 100
        assert {row.id for row in accounts} == {row.account_id for row in applied}
        assert all(row.status == "pending" for row in accounts)
        selected = accounts[0].id
        metadata = await service.credentials(
            actor=actor, account_id=selected, before=None, limit=10
        )
        assert len(metadata) == 1 and metadata[0].status == "active"
        with pytest.raises(ProviderAccountConflict):
            await service.revoke(actor=actor, account_id=selected, credential_id=metadata[0].id)
        for account in accounts:
            await service.set_status(
                actor=actor, account_id=account.id, status=ProviderAccountStatus.DISABLED
            )
        await service.revoke(actor=actor, account_id=selected, credential_id=metadata[0].id)
        await service.revoke(actor=actor, account_id=selected, credential_id=metadata[0].id)
        revoked = await service.credentials(actor=actor, account_id=selected, before=None, limit=10)
        assert revoked[0].status == "revoked"
        async with engine.connect() as conn:
            counts = (await conn.execute(text("""
                SELECT count(*), count(*) FILTER (WHERE status='disabled')
                FROM providers.provider_accounts WHERE provider_id=:provider
            """), params)).one()
            assert counts == (100, 100)
            credentials = (await conn.execute(text("""
                SELECT c.ciphertext FROM security.provider_credentials c
                JOIN providers.provider_accounts a ON a.id=c.account_id
                WHERE a.provider_id=:provider
            """), params)).scalars().all()
            assert len(credentials) == 100
            assert all(b"fixture-secret-" not in value for value in credentials)
            audit = (await conn.execute(text("""
                SELECT action, count(*) FROM security.audit_log
                WHERE actor_id=:actor AND action IN (
                    'provider_account.create', 'provider_account.disabled',
                    'provider_credential.revoke'
                ) GROUP BY action
            """), {"actor": str(user)})).all()
            assert dict(audit) == {
                "provider_account.create": 100, "provider_account.disabled": 100,
                "provider_credential.revoke": 1
            }
    finally:
        await core.dispose()
        await engine.dispose()
