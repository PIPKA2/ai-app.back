from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class CatalogEntry:
    id: UUID
    enabled: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class PublishedPrice:
    id: UUID
    version: int
    credits: int
