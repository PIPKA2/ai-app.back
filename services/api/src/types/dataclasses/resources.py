from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ..protocols.analytics import AnalyticsReader
from ..protocols.assets import AssetDownloadSigner
from ..protocols.credentials import KeyEncryptionProvider
from ..protocols.readiness import Readiness
from ..protocols.support_admin import QueueReader

if TYPE_CHECKING:
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncEngine

    from ...services.media_upload import MediaUploadService


@dataclass(frozen=True, slots=True)
class Resources:
    postgres: AsyncEngine
    sessions: PostgreSQLSessionFactory
    redis_auth: Redis
    redis_runtime: Redis
    readiness: Readiness
    credential_keys: KeyEncryptionProvider | None = None
    asset_download_signer: AssetDownloadSigner | None = None
    media_upload: MediaUploadService | None = None
    analytics_reader: AnalyticsReader | None = None
    queue_reader: QueueReader | None = None
