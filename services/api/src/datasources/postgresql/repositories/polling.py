from ai_types.dtos.v1.polling import PollClaim, PollReceiptRequest
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import POLL_INTERVAL_SECONDS, POLL_LEASE_SECONDS, POLL_TRANSITIONS
from ....errors.attempt_claims import AttemptClaimUnavailable, PollReceiptDenied
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries
from .attempt_events import append_attempt_event


class PostgreSQLPolling:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    @staticmethod
    def _binding(*, identity: ServiceIdentity, lease: InstanceLease) -> dict[str, object]:
        return {
            "provider_id": identity.provider_id,
            "provider": identity.provider,
            "service_id": identity.id,
            "auth_version": identity.auth_version,
            "instance_id": str(lease.instance_id),
            "manifest_version": lease.manifest_version,
            "manifest_digest": lease.manifest_digest,
        }

    async def claim(self, *, identity: ServiceIdentity, lease: InstanceLease) -> PollClaim | None:
        params = self._binding(identity=identity, lease=lease)
        params["lease_seconds"] = POLL_LEASE_SECONDS
        try:
            async with self._sessions.transaction() as session:
                generation = (
                    await session.execute(queries.POLL_LOCK_GENERATION, params)
                ).scalar_one_or_none()
                if generation is None:
                    return None
                params["generation_id"] = generation
                attempt = (
                    await session.execute(queries.POLL_LOCK_ATTEMPT, params)
                ).scalar_one_or_none()
                if attempt is None:
                    return None
                params["attempt_id"] = attempt
                row = (
                    (await session.execute(queries.POLL_BIND_ATTEMPT, params))
                    .mappings()
                    .one_or_none()
                )
                if row is None:
                    return None
                return PollClaim(instance_id=lease.instance_id, **row)
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None

    async def record(
        self, *, identity: ServiceIdentity, lease: InstanceLease, request: PollReceiptRequest
    ) -> bool:
        params = self._binding(identity=identity, lease=lease)
        state = request.state
        params.update(
            generation_id=request.generation_id,
            attempt_id=request.attempt_id,
            fence=request.fence,
            state=state.value,
            result_count=request.result_count,
        )
        transition = POLL_TRANSITIONS[state]
        params.update(
            attempt_status=transition.attempt_status,
            generation_status=transition.generation_status,
            error_code=transition.error_code,
            poll_seconds=POLL_INTERVAL_SECONDS,
        )
        try:
            async with self._sessions.transaction() as session:
                generation = (
                    (await session.execute(queries.POLL_REPORT_LOCK_GENERATION, params))
                    .mappings()
                    .one_or_none()
                )
                if generation is None:
                    raise PollReceiptDenied()
                attempt = (
                    await session.execute(queries.POLL_REPORT_LOCK_ATTEMPT, params)
                ).scalar_one_or_none()
                if attempt is None:
                    raise PollReceiptDenied()
                previous = (
                    (await session.execute(queries.POLL_FIND_OBSERVATION, params))
                    .mappings()
                    .one_or_none()
                )
                if previous is not None:
                    if (
                        previous["state"] != state.value
                        or previous["result_count"] != request.result_count
                    ):
                        raise PollReceiptDenied()
                    return False
                if generation["status"] != "processing" or attempt != "processing":
                    raise PollReceiptDenied()
                if (
                    await session.execute(queries.POLL_FINISH_ATTEMPT, params)
                ).scalar_one_or_none() is None:
                    raise PollReceiptDenied()
                await session.execute(queries.POLL_INSERT_OBSERVATION, params)
                if transition.generation_status != "processing":
                    params["state_version"] = generation["state_version"]
                    version = (
                        await session.execute(queries.POLL_FINISH_GENERATION, params)
                    ).scalar_one_or_none()
                    if version is None:
                        raise PollReceiptDenied()
                    await append_attempt_event(
                        session,
                        params=params,
                        version=version,
                        event_type=f"generation.{transition.generation_status}",
                        status=transition.generation_status,
                    )
                return True
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None
