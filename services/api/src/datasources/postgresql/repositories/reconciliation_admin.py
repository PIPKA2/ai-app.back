from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.identity import PermissionDenied
from ....errors.support_admin import ManualReconciliationConflict, SupportReadUnavailable
from ....types.dataclasses.authenticated_user import AuthenticatedUser
from ....types.dtos.support_admin import ReconciliationRequest, ReconciliationResponse
from .. import queries
from .attempt_events import append_attempt_event
from .identity import UserRepository


class ReconciliationRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def resume_polling(
        self, *, actor: AuthenticatedUser, attempt_id: UUID, request: ReconciliationRequest
    ) -> ReconciliationResponse:
        try:
            async with self._sessions.transaction() as session:
                user = await UserRepository(session=session).get(actor.user.id, for_update=True)
                if (
                    user is None or user.role != "admin" or user.status != "active"
                    or user.auth_version != actor.session.auth_version
                ):
                    raise PermissionDenied()
                params: dict[str, object] = {
                    "attempt_id": attempt_id,
                    "fence": request.expected_fence,
                    "state_version": request.expected_state_version,
                }
                generation = (
                    (await session.execute(queries.RECONCILE_LOCK_GENERATION, params))
                    .mappings().one_or_none()
                )
                if generation is None:
                    raise ManualReconciliationConflict()
                generation_id = generation["generation_id"]
                params["generation_id"] = generation_id
                if (
                    await session.execute(queries.RECONCILE_LOCK_KNOWN_ATTEMPT, params)
                ).scalar_one_or_none() is None:
                    raise ManualReconciliationConflict()
                fence = (
                    await session.execute(queries.RECONCILE_RESUME_ATTEMPT, params)
                ).scalar_one_or_none()
                version = (
                    await session.execute(queries.RECONCILE_RESUME_GENERATION, params)
                ).scalar_one_or_none()
                if fence is None or version is None:
                    raise ManualReconciliationConflict()
                await append_attempt_event(
                    session, params=params, version=version,
                    event_type="generation.processing", status="processing",
                )
                await session.execute(
                    queries.AUDIT_MANUAL_RECONCILIATION,
                    {
                        "id": uuid4(), "actor": str(actor.user.id), "attempt": str(attempt_id),
                        "metadata": {
                            "generation_id": str(generation_id),
                            "evidence_ref": str(request.evidence_ref),
                            "evidence_sha256": request.evidence_sha256,
                            "previous_fence": request.expected_fence,
                            "new_fence": fence, "state_version": version,
                        },
                    },
                )
                return ReconciliationResponse(
                    generation_id=generation_id, attempt_id=attempt_id,
                    state_version=version, fence=fence,
                )
        except SQLAlchemyError:
            raise SupportReadUnavailable() from None
