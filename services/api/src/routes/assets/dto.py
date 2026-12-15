from datetime import datetime
from uuid import UUID

from ai_types.interfaces.base import BModel
from pydantic import Field

from ...types.dataclasses.assets import GenerationAsset


class AssetResponse(BModel):
    id: UUID
    output_index: int
    kind: str
    content_type: str
    byte_size: int
    sha256: str
    created_at: datetime

    @classmethod
    def from_record(cls, record: GenerationAsset) -> "AssetResponse":
        return cls(
            id=record.id,
            output_index=record.output_index,
            kind=record.kind,
            content_type=record.content_type,
            byte_size=record.byte_size,
            sha256=record.sha256.hex(),
            created_at=record.created_at,
        )


class AssetListResponse(BModel):
    items: list[AssetResponse]


class AssetDownloadResponse(BModel):
    download_url: str = Field(repr=False)
    expires_in: int
