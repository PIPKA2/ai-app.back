from uuid import UUID

from sqlalchemy.engine import RowMapping

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import SETTLEMENT_MAX_OUTPUTS
from ....errors.assets import AssetUnavailable
from ....types.dataclasses.assets import GenerationAsset
from .. import queries


class PostgreSQLAssets:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    @staticmethod
    def _asset(row: RowMapping) -> GenerationAsset:
        if row["sha256"] is None:
            raise AssetUnavailable()
        return GenerationAsset(**{**dict(row), "sha256": bytes(row["sha256"])})

    async def list_for_generation(
        self, *, user_id: UUID, generation_id: UUID
    ) -> tuple[GenerationAsset, ...] | None:
        async with self._sessions.session() as session:
            rows = (
                (
                    await session.execute(
                        queries.ASSETS_BY_GENERATION,
                        {
                            "user_id": user_id,
                            "generation_id": generation_id,
                            "limit": SETTLEMENT_MAX_OUTPUTS + 1,
                        },
                    )
                )
                .mappings()
                .all()
            )
            if not rows:
                return None
            if len(rows) > SETTLEMENT_MAX_OUTPUTS:
                raise AssetUnavailable()
            return tuple(self._asset(row) for row in rows if row["id"] is not None)

    async def get(self, *, user_id: UUID, asset_id: UUID) -> GenerationAsset | None:
        async with self._sessions.session() as session:
            row = (
                (
                    await session.execute(
                        queries.ASSET_BY_ID,
                        {
                            "user_id": user_id,
                            "asset_id": asset_id,
                        },
                    )
                )
                .mappings()
                .one_or_none()
            )
            return self._asset(row) if row is not None else None
