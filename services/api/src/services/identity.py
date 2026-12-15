from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from ..datasources.redis.repositories.user_sessions import UserSessionStore
from ..errors.identity import (
    AuthUnavailable,
    IdentityConflict,
    InvalidCredentials,
    InvalidSession,
)
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.user import UserAccount
from ..types.dataclasses.user_sessions import SessionIdentity, TokenPair
from ..types.protocols.uow import UnitOfWorkProtocol
from .passwords import PasswordService


class IdentityService:
    def __init__(
        self,
        *,
        uow: UnitOfWorkProtocol,
        sessions: UserSessionStore,
        passwords: PasswordService,
    ) -> None:
        self._uow = uow
        self._sessions = sessions
        self._passwords = passwords

    async def register(self, *, email: str, password: str, ip: str) -> UserAccount:
        email = email.lower()
        await self._sessions.rate_limit(operation="register", ip=ip, email=email)
        encoded = await self._passwords.hash(password)
        user_id = uuid4()
        try:
            async with self._uow.open() as uow:
                if not await uow.users.create(user_id=user_id, email=email, password_hash=encoded):
                    raise IdentityConflict()
                await uow.wallets.create(user_id=user_id, wallet_id=uuid4())
                await uow.users.audit(user_id=user_id, event_type="registered")
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc
        return UserAccount(id=user_id, email=email, status="active", role="user")

    async def login(self, *, email: str, password: str, ip: str) -> TokenPair:
        email = email.lower()
        await self._sessions.rate_limit(operation="login", ip=ip, email=email)
        try:
            async with self._uow.open() as uow:
                identity = await uow.users.credentials(email)
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc
        # No connection or transaction held while running Argon2.
        verified = await self._passwords.verify(
            password, identity.password_hash if identity else None
        )
        if not verified or identity is None or identity.user.status != "active":
            raise InvalidCredentials()
        user = identity.user
        try:
            async with self._uow.open() as uow:
                current = await uow.users.get(user.id)
                if (
                    current is None
                    or current.status != "active"
                    or current.auth_version != user.auth_version
                ):
                    raise InvalidCredentials()
                await uow.users.audit(user_id=user.id, event_type="login_verified")
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc
        return await self._sessions.issue(user_id=user.id, auth_version=user.auth_version)

    async def _current(self, identity: SessionIdentity) -> AuthenticatedUser:
        try:
            async with self._uow.open() as uow:
                user = await uow.users.get(identity.user_id)
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc
        if user is None or user.status != "active" or user.auth_version != identity.auth_version:
            await self._sessions.revoke(identity)
            raise InvalidSession()
        return AuthenticatedUser(user=user, session=identity)

    async def authenticate(self, token: str) -> AuthenticatedUser:
        return await self._current(await self._sessions.resolve(token))

    async def refresh(self, *, token: str, ip: str) -> TokenPair:
        await self._sessions.rate_limit(operation="refresh", ip=ip)
        pair = await self._sessions.rotate(token)
        # The old token has been consumed. If this fails, client must log in again.
        await self._current(pair.identity)
        return pair

    async def logout(self, user: AuthenticatedUser) -> None:
        await self._sessions.revoke(user.session)
