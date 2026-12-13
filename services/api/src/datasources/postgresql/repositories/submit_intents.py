from uuid import uuid4

from ai_types.dtos.v1.attempts import SubmitIntentRequest
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import ATTEMPT_SUBMIT_LEASE_SECONDS, OUTBOX_EVENT_EXCHANGE
from ....errors.attempt_claims import AttemptClaimUnavailable, SubmitIntentDenied
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries


class PostgreSQLSubmitIntents:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    @staticmethod
    async def _event(session: AsyncSession, *, params: dict, version: int,
                     event_type: str, status: str) -> None:
        event_id = uuid4()
        event = {'event_id': str(event_id), 'schema_version': 1,
                 'generation_id': str(params['generation_id']), 'attempt_id': str(params['attempt_id']),
                 'state_version': version, 'status': status}
        data = {**params, 'id': event_id, 'state_version': version, 'event_type': event_type, 'payload': event}
        await session.execute(queries.INTENT_EVENT, data)
        await session.execute(queries.DISPATCH_OUTBOX, {**data, 'exchange': OUTBOX_EVENT_EXCHANGE,
                                                        'routing_key': event_type})

    async def begin(self, *, identity: ServiceIdentity, lease: InstanceLease,
                    request: SubmitIntentRequest) -> str:
        params = {'generation_id': request.generation_id, 'attempt_id': request.attempt_id,
                  'instance_id': str(request.instance_id), 'fence': request.fence,
                  'provider_id': identity.provider_id, 'provider': identity.provider,
                  'service_id': identity.id, 'auth_version': identity.auth_version,
                  'manifest_version': lease.manifest_version, 'manifest_digest': lease.manifest_digest,
                  'lease_seconds': ATTEMPT_SUBMIT_LEASE_SECONDS}
        try:
            async with self._sessions.transaction() as session:
                version = (await session.execute(queries.INTENT_LOCK_GENERATION, params)).scalar_one_or_none()
                if version is None:
                    raise SubmitIntentDenied()
                key = (await session.execute(queries.INTENT_LOCK_ATTEMPT, params)).scalar_one_or_none()
                if key is None:
                    raise SubmitIntentDenied()
                if (await session.execute(queries.CLAIM_AUTHORIZE, params)).scalar_one_or_none() is None:
                    raise SubmitIntentDenied()
                if (await session.execute(queries.INTENT_UPDATE_ATTEMPT, params)).scalar_one_or_none() is None:
                    raise SubmitIntentDenied()
                params['state_version'] = version
                updated = (await session.execute(queries.INTENT_UPDATE_GENERATION, params)).scalar_one_or_none()
                if updated is None:
                    raise SubmitIntentDenied()
                await self._event(session, params=params, version=updated,
                                  event_type='generation.submitting', status='submitting')
                return key
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None

    async def quarantine_expired(self, *, limit: int) -> int:
        if not 1 <= limit <= 100:
            raise ValueError('Invalid recovery limit')
        try:
            async with self._sessions.transaction() as session:
                rows = (await session.execute(queries.INTENT_EXPIRED_GENERATIONS, {'limit': limit})).mappings().all()
                count = 0
                for row in rows:
                    params = {'generation_id': row['id'], 'state_version': row['state_version']}
                    attempt = (await session.execute(queries.INTENT_EXPIRED_ATTEMPT, params)).scalar_one_or_none()
                    if attempt is None:
                        continue
                    params['attempt_id'] = attempt
                    if (await session.execute(queries.INTENT_QUARANTINE_ATTEMPT, params)).scalar_one_or_none() is None:
                        continue
                    version = (await session.execute(queries.INTENT_QUARANTINE_GENERATION, params)).scalar_one_or_none()
                    if version is None:
                        raise AttemptClaimUnavailable()
                    await self._event(session, params=params, version=version,
                                      event_type='generation.needs_reconciliation', status='needs_reconciliation')
                    count += 1
                return count
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None
