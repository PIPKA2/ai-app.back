from uuid import uuid4

from ai_storage.keys import MediaFormat, output_key
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import TextClause

from ....config.constants import MEDIA_OPERATION_CONTENT_TYPES, SETTLEMENT_MAX_BYTES, SETTLEMENT_MAX_OUTPUTS
from ....errors.billing import BillingConflict
from ....types.dataclasses.settlement import SettlementCandidate
from .. import queries
from .attempt_events import append_attempt_event


class PostgreSQLSettlement:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def _require(self, statement: TextClause, params: dict) -> None:
        if (await self._session.execute(statement, params)).scalar_one_or_none() is None:
            raise BillingConflict()

    async def complete(self, *, candidate: SettlementCandidate) -> bool:
        # Caller must already hold the wallet lock (wallet -> generation -> attempt -> account).
        params = {'generation_id': candidate.generation_id, 'user_id': candidate.user_id}
        generation = (await self._session.execute(queries.SETTLEMENT_LOCK_GENERATION, params)).mappings().one_or_none()
        if generation is None or generation['status'] != 'uploading':
            return False
        attempt = (await self._session.execute(queries.SETTLEMENT_LOCK_ATTEMPT, params)).mappings().one_or_none()
        if attempt is None:
            return False
        params.update(attempt)
        rows = (await self._session.execute(queries.SETTLEMENT_RECEIPTS, params)).mappings().all()
        if not rows:
            return False
        expected = attempt['result_count']
        content_type = MEDIA_OPERATION_CONTENT_TYPES.get(generation['operation'])
        if (expected is None or not 1 <= expected <= SETTLEMENT_MAX_OUTPUTS
                or len(rows) != expected or content_type is None
                or sum(row['byte_size'] for row in rows) > SETTLEMENT_MAX_BYTES):
            raise BillingConflict()
        media_format, kind = (MediaFormat.PNG, 'image') if content_type == 'image/png' else (MediaFormat.MP4, 'video')
        for index, row in enumerate(rows):
            key = output_key(user_id=candidate.user_id, generation_id=candidate.generation_id,
                             attempt_id=attempt['attempt_id'], output_index=index, media_format=media_format)
            if (row['output_index'] != index or row['object_key'] != key or row['content_type'] != content_type
                    or row['byte_size'] <= 0 or len(row['sha256']) != 32):
                raise BillingConflict()
        await self._require(queries.SETTLEMENT_LOCK_ACCOUNT, params)
        await self._require(queries.SETTLEMENT_RELEASE_RESERVATION, params)
        await self._require(queries.SETTLEMENT_RELEASE_ACCOUNT, params)
        for row in rows:
            await self._session.execute(queries.SETTLEMENT_INSERT_ASSET, {**params, **row, 'id': uuid4(), 'kind': kind})
        await self._require(queries.SETTLEMENT_FINISH_ATTEMPT, params)
        version = (await self._session.execute(queries.SETTLEMENT_FINISH_GENERATION, params)).scalar_one_or_none()
        if version is None:
            raise BillingConflict()
        await append_attempt_event(self._session, params=params, version=version,
                                   event_type='generation.completed', status='completed')
        return True
