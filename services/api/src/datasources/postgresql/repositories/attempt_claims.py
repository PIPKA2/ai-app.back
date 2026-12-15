from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.dtos.v1.registry import InstanceLease
from ai_types.enums.claims import ClaimDisposition
from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import ATTEMPT_CLAIM_LEASE_SECONDS, ATTEMPT_INBOX_CONSUMER
from ....errors.attempt_claims import AttemptClaimUnavailable
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries


class AttemptClaimRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def claim(
        self, *, identity: ServiceIdentity, lease: InstanceLease, command: SubmitCommand
    ) -> ClaimDisposition:
        params = {
            "message_id": command.message_id,
            "generation_id": command.generation_id,
            "attempt_id": command.attempt_id,
            "provider_id": identity.provider_id,
            "provider": identity.provider,
            "account_id": command.account_id,
            "routing_key": f"generation.{identity.provider}.v1",
            "payload": command.model_dump(mode="json"),
            "consumer": ATTEMPT_INBOX_CONSUMER,
            "fence": command.fence,
            "service_id": identity.id,
            "auth_version": identity.auth_version,
            "instance_id": str(lease.instance_id),
            "lease_seconds": ATTEMPT_CLAIM_LEASE_SECONDS,
        }
        try:
            async with self._sessions.transaction() as session:
                if (
                    await session.execute(queries.CLAIM_COMMAND, params)
                ).scalar_one_or_none() is None:
                    return ClaimDisposition.REJECT
                generation = (
                    (await session.execute(queries.CLAIM_LOCK_GENERATION, params))
                    .mappings()
                    .one_or_none()
                )
                if generation is None:
                    return ClaimDisposition.REJECT
                attempt = (
                    (await session.execute(queries.CLAIM_LOCK_ATTEMPT, params))
                    .mappings()
                    .one_or_none()
                )
                if attempt is None:
                    return ClaimDisposition.REJECT
                # A repeated delivery is acknowledged but NEVER returns a new grant,
                # even after lease expiry. Recovery must use a separate fenced path.
                if (
                    await session.execute(queries.CLAIM_INBOX_EXISTS, params)
                ).scalar_one_or_none() is not None:
                    return ClaimDisposition.DUPLICATE
                if (
                    attempt["fence"] != command.fence
                    or attempt["status"] != "reserved"
                    or attempt["worker_service_id"] is not None
                    or attempt["external_task_id"] is not None
                    or generation["status"] != "dispatched"
                    or not generation["within_deadline"]
                ):
                    return ClaimDisposition.REJECT
                if (
                    attempt["manifest_version"] != lease.manifest_version
                    or attempt["manifest_digest"] != lease.manifest_digest
                ):
                    return ClaimDisposition.RETRY
                if (
                    await session.execute(queries.CLAIM_AUTHORIZE, params)
                ).scalar_one_or_none() is None:
                    return ClaimDisposition.RETRY
                if (
                    await session.execute(queries.CLAIM_BIND_ATTEMPT, params)
                ).scalar_one_or_none() is None:
                    raise AttemptClaimUnavailable()
                if (
                    await session.execute(queries.CLAIM_INSERT_INBOX, params)
                ).scalar_one_or_none() is None:
                    # Roll back binding if the inbox insert could not be committed.
                    raise AttemptClaimUnavailable()
                return ClaimDisposition.CLAIMED
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None
