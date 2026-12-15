from typing import Protocol
from uuid import UUID

from ..dataclasses.assets import GenerationAsset


class AssetRepository(Protocol):
    async def list_for_generation(
        self, *, user_id: UUID, generation_id: UUID
    ) -> tuple[GenerationAsset, ...] | None: ...

    async def get(self, *, user_id: UUID, asset_id: UUID) -> GenerationAsset | None: ...


class AssetDownloadSigner(Protocol):
    async def sign(self, *, key: str, filename: str, content_type: str, expires_in: int) -> str: ...
