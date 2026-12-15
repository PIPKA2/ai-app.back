from uuid import UUID

from pydantic import BaseModel, ValidationError

from ..errors.identity import PermissionDenied, ResourceNotFound
from ..errors.support_admin import SupportReadUnavailable
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dtos.support_admin import (
    GenerationQuery,
    SupportCursor,
    SupportGeneration,
    SupportLedgerEntry,
    SupportPage,
    SupportPageQuery,
    SupportUser,
    SupportWallet,
    UserQuery,
)
from ..types.protocols.support_admin import SupportReader, SupportRow


def page[T: BaseModel](
    rows: list[SupportRow], *, limit: int, model: type[T]
) -> SupportPage[T]:
    try:
        items = [model.model_validate(row) for row in rows[:limit]]
        cursor = SupportCursor.model_validate({
            "created_at": rows[limit - 1]["created_at"], "id": rows[limit - 1]["id"]
        }) if len(rows) > limit else None
        return SupportPage(items=items, next_cursor=cursor)
    except (ValidationError, KeyError):
        raise SupportReadUnavailable() from None


class SupportService:
    def __init__(self, *, reader: SupportReader) -> None:
        self._reader = reader

    async def users(
        self, *, actor: AuthenticatedUser, query: UserQuery
    ) -> SupportPage[SupportUser]:
        if actor.user.role != "admin":
            raise PermissionDenied()
        return page(await self._reader.users(query), limit=query.limit, model=SupportUser)

    async def generations(
        self, *, actor: AuthenticatedUser, query: GenerationQuery
    ) -> SupportPage[SupportGeneration]:
        if actor.user.role not in {"admin", "support"}:
            raise PermissionDenied()
        return page(
            await self._reader.generations(query), limit=query.limit, model=SupportGeneration
        )

    async def wallet(
        self, *, actor: AuthenticatedUser, user_id: UUID, query: SupportPageQuery
    ) -> SupportWallet:
        if actor.user.role != "admin":
            raise PermissionDenied()
        result = await self._reader.wallet(user_id, query)
        if result is None:
            raise ResourceNotFound()
        wallet, entries = result
        try:
            return SupportWallet.model_validate({
                **wallet, "ledger": page(entries, limit=query.limit, model=SupportLedgerEntry)
            })
        except ValidationError:
            raise SupportReadUnavailable() from None
