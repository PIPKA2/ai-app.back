from uuid import UUID

from ai_storage.errors import MediaStorageError
from ai_storage.keys import output_key
from sqlalchemy.exc import SQLAlchemyError

from ..config.constants import (
    ASSET_DOWNLOAD_TTL,
    ASSET_OUTPUT_FORMATS,
    SETTLEMENT_MAX_BYTES,
    SETTLEMENT_MAX_OUTPUTS,
)
from ..errors.assets import AssetUnavailable
from ..errors.identity import ResourceNotFound
from ..types.dataclasses.assets import GenerationAsset
from ..types.protocols.assets import AssetDownloadSigner, AssetRepository


class AssetService:
    def __init__(self, *, repository: AssetRepository, signer: AssetDownloadSigner | None) -> None:
        self._repository = repository
        self._signer = signer

    @staticmethod
    def _validate(asset: GenerationAsset, *, user_id: UUID) -> None:
        media_format = ASSET_OUTPUT_FORMATS.get((asset.kind, asset.content_type))
        if (
            asset.user_id != user_id
            or media_format is None
            or not 0 <= asset.output_index < SETTLEMENT_MAX_OUTPUTS
            or not 0 < asset.byte_size <= SETTLEMENT_MAX_BYTES
            or len(asset.sha256) != 32
        ):
            raise AssetUnavailable()
        if asset.object_key != output_key(
            user_id=user_id,
            generation_id=asset.generation_id,
            attempt_id=asset.attempt_id,
            output_index=asset.output_index,
            media_format=media_format,
        ):
            raise AssetUnavailable()

    async def list(self, *, user_id: UUID, generation_id: UUID) -> tuple[GenerationAsset, ...]:
        try:
            assets = await self._repository.list_for_generation(
                user_id=user_id, generation_id=generation_id
            )
        except SQLAlchemyError:
            raise AssetUnavailable() from None
        if assets is None:
            raise ResourceNotFound()
        if len(assets) > SETTLEMENT_MAX_OUTPUTS or len({a.output_index for a in assets}) != len(
            assets
        ):
            raise AssetUnavailable()
        for asset in assets:
            if asset.generation_id != generation_id:
                raise AssetUnavailable()
            self._validate(asset, user_id=user_id)
        return assets

    async def download(self, *, user_id: UUID, asset_id: UUID) -> str:
        try:
            asset = await self._repository.get(user_id=user_id, asset_id=asset_id)
        except SQLAlchemyError:
            raise AssetUnavailable() from None
        if asset is None:
            raise ResourceNotFound()
        if asset.id != asset_id:
            raise AssetUnavailable()
        self._validate(asset, user_id=user_id)
        if self._signer is None:
            raise AssetUnavailable()
        media_format = ASSET_OUTPUT_FORMATS[(asset.kind, asset.content_type)]
        try:
            return await self._signer.sign(
                key=asset.object_key,
                filename=f"{asset.id}.{media_format.value}",
                content_type=asset.content_type,
                expires_in=ASSET_DOWNLOAD_TTL,
            )
        except MediaStorageError:
            raise AssetUnavailable() from None
