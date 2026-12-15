from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError

from ..config.constants import (
    API_KEY_LIMIT,
    API_KEY_MAX_DAYS,
    KEY_PREFIX,
    TOKEN_BYTES,
    TOKEN_LENGTH,
)
from ..errors.identity import (
    APIKeyLimitReached,
    AuthUnavailable,
    InvalidSession,
    ResourceNotFound,
)
from ..types.dataclasses.api_keys import APIKey, IssuedAPIKey, UserPrincipal
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.uow import UnitOfWork
from ..types.enums.identity import UserScope
from ..types.protocols.uow import UnitOfWorkProtocol


class APIKeyService:
    def __init__(self, *, uow: UnitOfWorkProtocol) -> None:
        self._uow = uow

    @staticmethod
    async def _check_owner(uow: UnitOfWork, actor: AuthenticatedUser) -> None:
        current = await uow.users.get(actor.user.id, for_update=True)
        if (
            current is None
            or current.status != "active"
            or current.auth_version != actor.session.auth_version
        ):
            raise InvalidSession()

    async def issue(
        self,
        *,
        actor: AuthenticatedUser,
        scopes: frozenset[UserScope],
        expires_in_days: int,
    ) -> IssuedAPIKey:
        if (
            not scopes
            or not scopes <= frozenset(UserScope)
            or not 1 <= expires_in_days <= API_KEY_MAX_DAYS
        ):
            raise ValueError("Invalid API key policy")
        now = datetime.now(UTC)
        secret = KEY_PREFIX + token_urlsafe(TOKEN_BYTES)
        key = APIKey(
            id=uuid4(),
            user_id=actor.user.id,
            prefix=secret[:12],
            scopes=scopes,
            created_at=now,
            expires_at=now + timedelta(days=expires_in_days),
        )
        try:
            async with self._uow.open() as uow:
                await self._check_owner(uow, actor)
                if await uow.api_keys.count_active(user_id=key.user_id, now=now) >= API_KEY_LIMIT:
                    raise APIKeyLimitReached()
                await uow.api_keys.create(key=key, digest=sha256(secret.encode("ascii")).digest())
                await uow.users.audit(
                    user_id=key.user_id,
                    event_type="api_key_created",
                    session_id=actor.session.session_id,
                )
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc
        return IssuedAPIKey(key=key, secret=secret)

    async def authenticate(self, token: str) -> UserPrincipal:
        body = token.removeprefix(KEY_PREFIX)
        if (
            not token.startswith(KEY_PREFIX)
            or len(body) != TOKEN_LENGTH
            or not body.isascii()
            or not all(c.isalnum() or c in "-_" for c in body)
        ):
            raise InvalidSession()
        try:
            async with self._uow.open() as uow:
                key = await uow.api_keys.find(
                    digest=sha256(token.encode("ascii")).digest(), now=datetime.now(UTC)
                )
                if key is None:
                    raise InvalidSession()
                user = await uow.users.get(key.user_id)
                if user is None or user.status != "active":
                    raise InvalidSession()
                return UserPrincipal(user=user, scopes=key.scopes, api_key_id=key.id)
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc

    async def revoke(self, *, actor: AuthenticatedUser, key_id: UUID) -> None:
        try:
            async with self._uow.open() as uow:
                await self._check_owner(uow, actor)
                if not await uow.api_keys.revoke(
                    user_id=actor.user.id, key_id=key_id, now=datetime.now(UTC)
                ):
                    raise ResourceNotFound()
                await uow.users.audit(
                    user_id=actor.user.id,
                    event_type="api_key_revoked",
                    session_id=actor.session.session_id,
                )
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc
