from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceIdentity:
    """Verified by the internal authentication boundary, never by request JSON."""

    id: UUID
    provider_id: UUID
    provider: str
    auth_version: int = 1
