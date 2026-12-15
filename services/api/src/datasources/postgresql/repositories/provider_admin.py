from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import ADMIN_ACCOUNT_STATUSES
from ....errors.identity import PermissionDenied
from ....errors.provider_accounts import (
    InvalidProviderAccount,
    ProviderAccountConflict,
    ProviderAccountNotFound,
    ProviderAccountUnavailable,
)
from ....types.dataclasses.authenticated_user import AuthenticatedUser
from ....types.dataclasses.credentials import EncryptedCredential
from ....types.dataclasses.providers import CredentialMetadata, ProviderAccountSnapshot
from ....types.enums.providers import ProviderAccountStatus
from .. import queries
from ..models.providers import ProviderAccountModel
from .credentials import ProviderCredentialRepository
from .identity import UserRepository
from .providers import ProviderAccountRepository


class ProviderAdminRepository:
    """Each administrative mutation owns one transaction, including its audit."""

    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def _transaction(self, actor: AuthenticatedUser) -> AsyncIterator[AsyncSession]:
        try:
            async with self._sessions.transaction() as session:
                user = await UserRepository(session=session).get(actor.user.id, for_update=True)
                if (
                    user is None
                    or user.role != "admin"
                    or user.status != "active"
                    or user.auth_version != actor.session.auth_version
                ):
                    raise PermissionDenied()
                yield session
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise ProviderAccountConflict() from None
            raise ProviderAccountUnavailable() from None
        except SQLAlchemyError:
            raise ProviderAccountUnavailable() from None

    @staticmethod
    async def _provider_id(session: AsyncSession, provider: str) -> UUID:
        value = (await session.execute(queries.provider_id_by_slug(provider))).scalar_one_or_none()
        if value is None:
            raise ProviderAccountNotFound()
        return value

    @staticmethod
    async def _lock_account(session: AsyncSession, account_id: UUID) -> ProviderAccountModel:
        row = (
            await session.execute(queries.lock_provider_account(account_id))
        ).scalar_one_or_none()
        if row is None:
            raise ProviderAccountNotFound()
        return row

    @staticmethod
    async def _audit(
        session: AsyncSession, *, actor: AuthenticatedUser, account_id: UUID, action: str
    ) -> None:
        await session.execute(
            queries.AUDIT_PROVIDER_ACCOUNT,
            {
                "id": uuid4(),
                "actor": str(actor.user.id),
                "action": action,
                "account": str(account_id),
            },
        )

    @staticmethod
    async def _next_version(session: AsyncSession, account_id: UUID) -> int:
        value = (await session.execute(queries.latest_credential_version(account_id))).scalar_one()
        return (value or 0) + 1

    @staticmethod
    async def _revoke_sessions(
        session: AsyncSession, *, row: ProviderAccountModel, through_version: int
    ) -> None:
        await session.execute(
            queries.ENQUEUE_SESSION_REVOCATIONS,
            {
                "provider_id": row.provider_id,
                "account_id": row.id,
                "through_version": through_version,
            },
        )

    async def create(
        self,
        *,
        actor: AuthenticatedUser,
        provider: str,
        label: str,
        max_concurrent_tasks: int,
        credential: EncryptedCredential,
    ) -> ProviderAccountSnapshot:
        scope = credential.scope
        if scope.version != 1 or scope.purpose != "generation":
            raise InvalidProviderAccount()
        async with self._transaction(actor) as session:
            provider_id = await self._provider_id(session, provider)
            session.add(
                ProviderAccountModel(
                    id=scope.account_id,
                    provider_id=provider_id,
                    label=label,
                    status=ProviderAccountStatus.PENDING,
                    max_concurrent_tasks=max_concurrent_tasks,
                )
            )
            await session.flush()
            await ProviderCredentialRepository(session=session).add(credential=credential)
            await self._audit(
                session, actor=actor, account_id=scope.account_id, action="provider_account.create"
            )
            return ProviderAccountSnapshot(
                id=scope.account_id,
                provider_id=provider_id,
                label=label,
                status=ProviderAccountStatus.PENDING,
                balance=None,
                reserved_balance=Decimal(0),
                balance_unit=None,
                max_concurrent_tasks=max_concurrent_tasks,
                active_tasks=0,
            )

    async def list_accounts(
        self, *, actor: AuthenticatedUser, provider: str, after: UUID | None, limit: int
    ) -> tuple[ProviderAccountSnapshot, ...]:
        async with self._transaction(actor) as session:
            provider_id = await self._provider_id(session, provider)
            return await ProviderAccountRepository(session=session).list_accounts(
                provider_id=provider_id,
                after=after,
                limit=limit,
            )

    async def existing_labels(
        self, *, actor: AuthenticatedUser, provider: str, labels: tuple[str, ...]
    ) -> frozenset[str]:
        async with self._transaction(actor) as session:
            provider_id = await self._provider_id(session, provider)
            result = await session.execute(
                queries.PROVIDER_IMPORT_LABELS,
                {"provider_id": provider_id, "labels": list(labels)},
            )
            return frozenset(result.scalars().all())

    async def credentials(
        self, *, actor: AuthenticatedUser, account_id: UUID, before: int | None, limit: int
    ) -> tuple[CredentialMetadata, ...]:
        async with self._transaction(actor) as session:
            await self._lock_account(session, account_id)
            result = await session.execute(
                queries.PROVIDER_CREDENTIAL_METADATA,
                {"account_id": account_id, "before": before, "limit": limit},
            )
            return tuple(CredentialMetadata(**dict(row)) for row in result.mappings().all())

    async def revoke(
        self, *, actor: AuthenticatedUser, account_id: UUID, credential_id: UUID
    ) -> None:
        async with self._transaction(actor) as session:
            account = await self._lock_account(session, account_id)
            params = {"account_id": account_id, "credential_id": credential_id}
            target = (
                await session.execute(queries.LOCK_PROVIDER_CREDENTIAL_VERSION, params)
            ).mappings().one_or_none()
            if target is None:
                raise ProviderAccountNotFound()
            if target["status"] == "revoked":
                return
            # A revocation is irreversible and must not strand a held remote job.
            if account.status != ProviderAccountStatus.DISABLED or account.active_tasks != 0:
                raise ProviderAccountConflict()
            held = (
                await session.execute(queries.PROVIDER_HELD_RESERVATIONS, params)
            ).scalar_one()
            if held:
                raise ProviderAccountConflict()
            if (
                await session.execute(queries.REVOKE_PROVIDER_CREDENTIAL, params)
            ).scalar_one_or_none() != credential_id:
                raise ProviderAccountConflict()
            if target["auth_type"] in ("password", "client_credentials"):
                await session.execute(
                    queries.ENQUEUE_EXACT_SESSION_REVOCATION,
                    {
                        "provider_id": account.provider_id,
                        "account_id": account_id,
                        "version": target["version"],
                    },
                )
            await session.execute(
                queries.AUDIT_PROVIDER_CREDENTIAL_REVOKE,
                {
                    "id": uuid4(),
                    "actor": str(actor.user.id),
                    "credential": str(credential_id),
                    "metadata": {"account_id": str(account_id), "version": target["version"]},
                },
            )

    async def next_version(self, *, actor: AuthenticatedUser, account_id: UUID) -> int:
        async with self._transaction(actor) as session:
            await self._lock_account(session, account_id)
            return await self._next_version(session, account_id)

    async def rotate(self, *, actor: AuthenticatedUser, credential: EncryptedCredential) -> int:
        scope = credential.scope
        if scope.purpose != "generation":
            raise InvalidProviderAccount()
        async with self._transaction(actor) as session:
            row = await self._lock_account(session, scope.account_id)
            if scope.version != await self._next_version(session, scope.account_id):
                raise ProviderAccountConflict()
            await self._revoke_sessions(session, row=row, through_version=scope.version - 1)
            # Retire the previous active version before inserting the next one.
            await session.execute(queries.retire_provider_credentials(scope))
            await ProviderCredentialRepository(session=session).add(credential=credential)
            if row.status in (ProviderAccountStatus.ACTIVE, ProviderAccountStatus.INVALID):
                row.status = ProviderAccountStatus.PENDING
            row.health_status = "unknown"
            row.last_health_at = None
            row.balance_checked_at = None
            row.updated_at = datetime.now(UTC)
            await self._audit(
                session, actor=actor, account_id=scope.account_id, action="provider_account.rotate"
            )
            return scope.version

    async def set_status(
        self, *, actor: AuthenticatedUser, account_id: UUID, status: ProviderAccountStatus
    ) -> None:
        if status not in ADMIN_ACCOUNT_STATUSES:
            raise InvalidProviderAccount()
        async with self._transaction(actor) as session:
            row = await self._lock_account(session, account_id)
            if status in (ProviderAccountStatus.DISABLED, ProviderAccountStatus.PENDING):
                held = (
                    await session.execute(
                        queries.PROVIDER_HELD_RESERVATIONS, {"account_id": account_id}
                    )
                ).scalar_one()
                if row.active_tasks != 0 or held:
                    raise ProviderAccountConflict()
            # Draining stops new assignments but must preserve credentials for
            # already accepted jobs. Only disabling revokes issued sessions.
            if status == ProviderAccountStatus.DISABLED:
                await self._revoke_sessions(
                    session,
                    row=row,
                    through_version=await self._next_version(session, account_id) - 1,
                )
            row.status = status
            row.updated_at = datetime.now(UTC)
            await self._audit(
                session,
                actor=actor,
                account_id=account_id,
                action=f"provider_account.{status.value}",
            )

    async def set_model_access(
        self, *, actor: AuthenticatedUser, account_id: UUID, provider_model_id: UUID, enabled: bool
    ) -> None:
        async with self._transaction(actor) as session:
            row = await self._lock_account(session, account_id)
            route = (
                await session.execute(
                    queries.provider_route_for_account(
                        provider_model_id=provider_model_id, provider_id=row.provider_id
                    )
                )
            ).scalar_one_or_none()
            if route is None:
                raise ProviderAccountNotFound()
            await session.execute(
                queries.upsert_account_model_access(
                    account_id=account_id,
                    provider_model_id=provider_model_id,
                    provider_id=row.provider_id,
                    enabled=enabled,
                )
            )
            await self._audit(
                session,
                actor=actor,
                account_id=account_id,
                action="provider_account.model_enable"
                if enabled
                else "provider_account.model_disable",
            )
