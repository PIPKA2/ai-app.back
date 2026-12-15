from datetime import UTC, datetime
from uuid import uuid4

from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import OUTBOX_COMMAND_EXCHANGE
from ....errors.attempt_claims import AttemptClaimUnavailable
from .. import queries
from .attempt_events import append_attempt_event


class PostgreSQLReservedRecovery:
    """Reissue only attempts that have not crossed the durable submit boundary."""

    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def recover_expired(self, *, limit: int) -> int:
        if not 1 <= limit <= 100:
            raise ValueError("Invalid recovery limit")
        try:
            async with self._sessions.transaction() as session:
                rows = (
                    (
                        await session.execute(
                            queries.RESERVED_RECOVERY_GENERATIONS,
                            {"limit": limit},
                        )
                    )
                    .mappings()
                    .all()
                )
                count = 0
                for row in rows:
                    params = {"generation_id": row["id"], "state_version": row["state_version"]}
                    attempt = (
                        (
                            await session.execute(
                                queries.RESERVED_RECOVERY_ATTEMPT,
                                params,
                            )
                        )
                        .mappings()
                        .one_or_none()
                    )
                    if attempt is None:
                        continue
                    params.update(attempt_id=attempt["id"], fence=attempt["fence"])
                    command = SubmitCommand(
                        schema_version=1,
                        message_id=uuid4(),
                        type="attempt.submit",
                        occurred_at=datetime.now(UTC),
                        correlation_id=row["id"],
                        generation_id=row["id"],
                        attempt_id=attempt["id"],
                        provider=attempt["provider"],
                        account_id=attempt["account_id"],
                        fence=attempt["fence"] + 1,
                        payload=SubmitPayload(
                            operation=attempt["operation"],
                            external_model_id=attempt["external_model_id"],
                            payload=attempt["request_payload"],
                        ),
                    )
                    fence = (
                        await session.execute(
                            queries.RESERVED_RECOVERY_RESET,
                            params,
                        )
                    ).scalar_one_or_none()
                    if fence != command.fence:
                        raise AttemptClaimUnavailable()
                    version = (
                        await session.execute(
                            queries.RESERVED_RECOVERY_VERSION,
                            params,
                        )
                    ).scalar_one_or_none()
                    if version is None:
                        raise AttemptClaimUnavailable()
                    await append_attempt_event(
                        session,
                        params=params,
                        version=version,
                        event_type="generation.dispatched",
                        status="dispatched",
                    )
                    await session.execute(
                        queries.DISPATCH_OUTBOX,
                        {
                            **params,
                            "id": command.message_id,
                            "event_type": command.type,
                            "exchange": OUTBOX_COMMAND_EXCHANGE,
                            "routing_key": f"generation.{command.provider}.v1",
                            "payload": command.model_dump(mode="json"),
                        },
                    )
                    count += 1
                return count
        except (SQLAlchemyError, ValueError):
            raise AttemptClaimUnavailable() from None
