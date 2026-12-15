from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from io import StringIO
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.models import UserAccountModel, WalletModel
from ai_api.datasources.postgresql.repositories import UserRepository, WalletRepository
from ai_api.datasources.postgresql.uow import UnitOfWorkFactory
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from libs.datasources.postgresql.base import Base
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

ROOT = Path(__file__).resolve().parents[1]


def test_migrations_offline() -> None:
    buffer = StringIO()
    config = Config(str(ROOT / "services/api/alembic.ini"), output_buffer=buffer)
    assert ScriptDirectory.from_config(config).get_current_head() == "0026"
    command.upgrade(config, "head", sql=True)
    sql = buffer.getvalue()
    assert "CREATE TABLE identity.user_accounts" in sql
    assert "CREATE TABLE billing.user_wallets" in sql
    assert "lower(email)" in sql
    assert "CHECK (available_balance >= 0)" in sql
    assert "UNIQUE (user_id, unit)" in sql
    assert "GRANT SELECT, INSERT ON TABLE identity.user_auth_events TO ai_core" in sql
    assert "access_token" not in sql
    assert len(Base.metadata.tables) == 16  # ORM coverage remains partial.
    for table in (
        "catalog.models",
        "catalog.provider_models",
        "catalog.provider_manifests",
        "providers.provider_accounts",
        "catalog.route_dispatch_costs",
        "providers.dispatch_limits",
        "security.provider_credentials",
        "security.service_identities",
        "security.provider_session_revocations",
        "generation.generations",
        "generation.generation_attempts",
        "generation.account_reservations",
        "generation.assets",
        "generation.poll_observations",
        "generation.media_receipts",
        "billing.wallet_holds",
        "billing.wallet_ledger",
        "billing.payment_orders",
        "integration.outbox",
        "integration.inbox",
        "security.audit_log",
        "billing.provider_cost_events",
        "subscriptions.plans",
        "subscriptions.user_subscriptions",
        "subscriptions.events",
    ):
        assert f"CREATE TABLE {table}" in sql
    assert "FOREIGN KEY (provider_model_id, provider_id, model_id, operation)" in sql
    assert "FOREIGN KEY (attempt_id, account_id)" in sql
    assert "FOREIGN KEY (generation_id, user_id)" in sql
    assert "GRANT SELECT, INSERT ON TABLE billing.wallet_ledger TO ai_core" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE billing.wallet_ledger" not in sql
    assert "WHERE status IN ('reserved','submitting','processing','uploading','unknown')" in sql
    assert "one_active_credential_per_purpose" in sql
    assert "fk_attempt_worker_service_provider" in sql
    assert "worker_auth_version IS NOT NULL" in sql
    assert "ADD COLUMN media_claimed_at timestamptz" in sql
    assert "generation_media_due_idx" in sql
    assert "CREATE VIEW integration.published_analytics_events" in sql
    assert "CREATE VIEW integration.legacy_ledger_analytics_events" in sql
    assert "CREATE VIEW integration.analytics_outbox_backlog" in sql


def test_migrations_downgrade_offline() -> None:
    buffer = StringIO()
    config = Config(str(ROOT / "services/api/alembic.ini"), output_buffer=buffer)
    command.downgrade(config, "0026:base", sql=True)
    sql = buffer.getvalue()
    assert sql.index("DROP TABLE billing.wallet_holds") < sql.index(
        "DROP TABLE generation.generations"
    )
    assert "DROP TABLE identity.user_accounts" in sql


@pytest.mark.asyncio
async def test_repository_mapping_and_row_lock() -> None:
    user_id = uuid4()
    account = UserAccountModel(
        id=user_id,
        email="fixture@example.test",
        role="user",
        status="active",
        password_hash="fixture-hash",
        auth_version=0,
    )
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=MagicMock())
    session.execute.return_value.scalar_one_or_none.return_value = account
    repository = UserRepository(session=session)
    user = await repository.get(user_id, for_update=True)
    assert user is not None and user.id == user_id
    assert not hasattr(user, "password_hash")
    stmt = session.execute.call_args.args[0]
    assert "FOR UPDATE" in str(stmt.compile(dialect=postgresql.dialect()))
    session.execute.return_value.scalar_one_or_none.return_value = WalletModel(
        id=uuid4(),
        user_id=user_id,
        unit="CREDIT",
        available_balance=70,
        reserved_balance=30,
        version=1,
    )
    wallet = await WalletRepository(session=session).get(user_id, for_update=True)
    assert wallet is not None and wallet.balance.available == 70
    assert wallet.balance.reserved == 30
    session.commit.assert_not_called()


@pytest.mark.asyncio
async def test_uow_uses_one_transaction_and_propagates_error() -> None:
    entered = []
    session = MagicMock(spec=AsyncSession)

    class FakeSessions:
        @asynccontextmanager
        async def transaction(self) -> AsyncIterator[AsyncSession]:
            entered.append("begin")
            try:
                yield session
            except ValueError:
                entered.append("rollback")
                raise
            else:
                entered.append("commit")

    factory = UnitOfWorkFactory(sessions=cast(PostgreSQLSessionFactory, FakeSessions()))
    async with factory.open() as uow:
        assert isinstance(uow.users, UserRepository)
        assert isinstance(uow.wallets, WalletRepository)
    with pytest.raises(ValueError):
        async with factory.open():
            raise ValueError("fixture")
    assert entered == ["begin", "commit", "begin", "rollback"]
