from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING
from libs.datasources.postgresql.session import PostgreSQLSessionFactory
from ..protocols.readiness import Readiness
from ..protocols.assets import AssetDownloadSigner
from ..protocols.credentials import KeyEncryptionProvider
if TYPE_CHECKING:
    from ...services.media_upload import MediaUploadService
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True, slots=True)
class Resources:
    postgres: "AsyncEngine"
    sessions: PostgreSQLSessionFactory
    redis_auth: "Redis"
    redis_runtime: "Redis"
    readiness: Readiness
    credential_keys: KeyEncryptionProvider | None = None
    asset_download_signer: AssetDownloadSigner | None = None
    media_upload: MediaUploadService | None = None
