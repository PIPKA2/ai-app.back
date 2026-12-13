from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.identity import PermissionDenied
from ....errors.service_auth import (
    ServiceAuthUnavailable, ServiceIdentityConflict, ServiceIdentityNotFound,
)
from ....types.dataclasses.authenticated_user import AuthenticatedUser
from ....types.dataclasses.registry import ServiceIdentity
from ....types.dataclasses.service_auth import ServiceCredential
from .identity import UserRepository


class ServiceIdentityRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def get(self, service_id: UUID) -> ServiceCredential | None:
        try:
            async with self._sessions.session() as session:
                result = await session.execute(text("""
                    SELECT s.id, s.provider_id, p.slug, s.enabled,
                           s.bootstrap_secret_hash, s.auth_version
                    FROM security.service_identities s
                    JOIN providers.providers p ON p.id = s.provider_id
                    WHERE s.id = :service_id
                """), {"service_id": service_id})
                row = result.one_or_none()
                if row is None:
                    return None
                return ServiceCredential(
                    identity=ServiceIdentity(id=row.id, provider_id=row.provider_id,
                                             provider=row.slug, auth_version=row.auth_version),
                    enabled=row.enabled, bootstrap_hash=row.bootstrap_secret_hash,
                )
        except SQLAlchemyError:
            raise ServiceAuthUnavailable() from None

    @staticmethod
    async def _admin(session: AsyncSession, actor: AuthenticatedUser) -> None:
        user = await UserRepository(session=session).get(actor.user.id, for_update=True)
        if (user is None or user.role != 'admin' or user.status != 'active'
                or user.auth_version != actor.session.auth_version):
            raise PermissionDenied()

    @staticmethod
    async def _audit(session: AsyncSession, *, actor: AuthenticatedUser, service_id: UUID,
                     action: str) -> None:
        await session.execute(text("""
            INSERT INTO security.audit_log
                (id, actor_type, actor_id, action, resource_type, resource_id)
            VALUES (:id, 'user', :actor, :action, 'service_identity', :resource)
        """), {'id': uuid4(), 'actor': str(actor.user.id), 'action': action, 'resource': str(service_id)})

    async def provision(self, *, actor: AuthenticatedUser, provider: str, name: str,
                        service_id: UUID, bootstrap_hash: str) -> ServiceIdentity:
        try:
            async with self._sessions.transaction() as session:
                await self._admin(session, actor)
                provider_id = (await session.execute(text("""
                    SELECT id FROM providers.providers WHERE slug = :slug FOR UPDATE
                """), {'slug': provider})).scalar_one_or_none()
                if provider_id is None:
                    raise ServiceIdentityNotFound()
                await session.execute(text("""
                    INSERT INTO security.service_identities
                        (id, provider_id, name, bootstrap_secret_hash)
                    VALUES (:id, :provider, :name, :hash)
                """), {'id': service_id, 'provider': provider_id, 'name': name, 'hash': bootstrap_hash})
                await self._audit(session, actor=actor, service_id=service_id, action='service.provision')
                return ServiceIdentity(id=service_id, provider_id=provider_id, provider=provider)
        except IntegrityError as exc:
            if getattr(exc.orig, 'sqlstate', None) == '23505':
                raise ServiceIdentityConflict() from None
            raise ServiceAuthUnavailable() from None
        except SQLAlchemyError:
            raise ServiceAuthUnavailable() from None

    async def _update(self, *, actor: AuthenticatedUser, service_id: UUID,
                      bootstrap_hash: str | None = None, enabled: bool | None = None) -> ServiceIdentity:
        # Only fixed, server-selected update statements; never interpolate user inputs.
        if bootstrap_hash is not None and enabled is None:
            statement = text("""
                UPDATE security.service_identities SET bootstrap_secret_hash = :hash
                WHERE id = :id RETURNING id, provider_id, auth_version
            """)
            values = {'hash': bootstrap_hash, 'id': service_id}
            action = 'service.rotate'
        elif enabled is not None and bootstrap_hash is None:
            statement = text("""
                UPDATE security.service_identities SET enabled = :enabled
                WHERE id = :id RETURNING id, provider_id, auth_version
            """)
            values = {'enabled': enabled, 'id': service_id}
            action = 'service.enable' if enabled else 'service.disable'
        else:
            raise ValueError('Invalid service update')
        try:
            async with self._sessions.transaction() as session:
                await self._admin(session, actor)
                row = (await session.execute(statement, values)).one_or_none()
                if row is None:
                    raise ServiceIdentityNotFound()
                provider = (await session.execute(text("""
                    SELECT slug FROM providers.providers WHERE id = :id
                """), {'id': row.provider_id})).scalar_one()
                await self._audit(session, actor=actor, service_id=service_id, action=action)
                return ServiceIdentity(id=row.id, provider_id=row.provider_id,
                                       provider=provider, auth_version=row.auth_version)
        except SQLAlchemyError:
            raise ServiceAuthUnavailable() from None

    async def rotate(self, *, actor: AuthenticatedUser, service_id: UUID,
                     bootstrap_hash: str) -> ServiceIdentity:
        return await self._update(actor=actor, service_id=service_id, bootstrap_hash=bootstrap_hash)

    async def set_enabled(self, *, actor: AuthenticatedUser, service_id: UUID,
                          enabled: bool) -> ServiceIdentity:
        return await self._update(actor=actor, service_id=service_id, enabled=enabled)
