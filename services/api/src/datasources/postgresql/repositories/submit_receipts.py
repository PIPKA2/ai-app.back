from ai_types.dtos.v1.attempts import SubmitReceiptRequest
from ai_types.dtos.v1.registry import InstanceLease
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import ATTEMPT_FIRST_POLL_SECONDS
from ....errors.attempt_claims import AttemptClaimUnavailable, SubmitReceiptDenied
from ....types.dataclasses.registry import ServiceIdentity
from .. import queries
from .attempt_events import append_attempt_event


class PostgreSQLSubmitReceipts:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def record(
        self, *, identity: ServiceIdentity, lease: InstanceLease, request: SubmitReceiptRequest
    ) -> bool:
        params = {
            "generation_id": request.generation_id,
            "attempt_id": request.attempt_id,
            "instance_id": str(request.instance_id),
            "fence": request.fence,
            "provider_id": identity.provider_id,
            "provider": identity.provider,
            "service_id": identity.id,
            "auth_version": identity.auth_version,
            "manifest_version": lease.manifest_version,
            "manifest_digest": lease.manifest_digest,
            "external_task_id": request.external_task_id,
            "poll_seconds": ATTEMPT_FIRST_POLL_SECONDS,
        }
        try:
            async with self._sessions.transaction() as session:
                generation = (
                    (await session.execute(queries.RECEIPT_LOCK_GENERATION, params))
                    .mappings()
                    .one_or_none()
                )
                if generation is None:
                    raise SubmitReceiptDenied()
                attempt = (
                    (await session.execute(queries.RECEIPT_LOCK_ATTEMPT, params))
                    .mappings()
                    .one_or_none()
                )
                if attempt is None:
                    raise SubmitReceiptDenied()
                if generation["status"] == attempt["status"] == "processing":
                    if attempt["external_task_id"] != request.external_task_id:
                        raise SubmitReceiptDenied()
                    return False
                if generation["status"] != "submitting" or attempt["status"] != "submitting":
                    raise SubmitReceiptDenied()
                if (
                    await session.execute(queries.RECEIPT_UPDATE_ATTEMPT, params)
                ).scalar_one_or_none() is None:
                    raise SubmitReceiptDenied()
                params["state_version"] = generation["state_version"]
                version = (
                    await session.execute(queries.RECEIPT_UPDATE_GENERATION, params)
                ).scalar_one_or_none()
                if version is None:
                    raise SubmitReceiptDenied()
                await append_attempt_event(
                    session,
                    params=params,
                    version=version,
                    event_type="generation.processing",
                    status="processing",
                )
                return True
        except IntegrityError:
            # Unique external ID is scoped to provider/account. Never reassign it.
            raise SubmitReceiptDenied() from None
        except SQLAlchemyError:
            raise AttemptClaimUnavailable() from None
