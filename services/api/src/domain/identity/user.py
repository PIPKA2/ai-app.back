from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class UserAccount:
    id: UUID
    email: str
    status: str
    role: str
    display_name: str | None = None
    auth_version: int = 0
