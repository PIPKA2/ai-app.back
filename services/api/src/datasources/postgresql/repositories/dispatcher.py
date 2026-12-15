from datetime import UTC, datetime
from uuid import UUID, uuid4

from ai_types.dtos.v1.messages import SubmitCommand, SubmitPayload
from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....config.constants import CATALOG_MAX_ROUTES, DISPATCH_HEALTH_MAX_AGE_SECONDS
from ....errors.dispatcher import DispatchUnavailable
from ....types.dataclasses.dispatcher import DispatchReservation, DispatchRoute
from .. import queries


class DispatchRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def due(self, *, limit: int) -> tuple[UUID, ...]:
        async with self._sessions.session() as session:
            return tuple(
                (await session.execute(queries.DISPATCH_DUE, {"limit": limit})).scalars().all()
            )

    async def routes(self, *, generation_id: UUID) -> tuple[DispatchRoute, ...]:
        async with self._sessions.session() as session:
            rows = (
                (
                    await session.execute(
                        queries.DISPATCH_ROUTES,
                        {
                            "generation_id": generation_id,
                            "limit": CATALOG_MAX_ROUTES + 1,
                        },
                    )
                )
                .mappings()
                .all()
            )
            if len(rows) > CATALOG_MAX_ROUTES:
                raise DispatchUnavailable()
            return tuple(DispatchRoute(**dict(row)) for row in rows)

    async def reserve(
        self, *, generation_id: UUID, route: DispatchRoute
    ) -> DispatchReservation | None:
        try:
            async with self._sessions.transaction() as session:
                params = {
                    "generation_id": generation_id,
                    "route_id": route.id,
                    "provider_id": route.provider_id,
                    "digest": route.manifest_digest,
                }
                generation = (
                    (await session.execute(queries.DISPATCH_LOCK_GENERATION, params))
                    .mappings()
                    .one_or_none()
                )
                if generation is None:
                    return None
                if (
                    await session.execute(queries.DISPATCH_LOCK_PROVIDER, params)
                ).scalar_one_or_none() is None:
                    return None
                current = (
                    (await session.execute(queries.DISPATCH_LOCK_ROUTE, params))
                    .mappings()
                    .one_or_none()
                )
                if current is None or DispatchRoute(**dict(current)) != route:
                    return None
                usage = (
                    await session.execute(queries.DISPATCH_PROVIDER_USAGE, params)
                ).scalar_one()
                if usage >= route.max_active_tasks:
                    return None
                params.update(
                    cost=route.estimated_cost,
                    cost_unit=route.cost_unit,
                    fresh_seconds=DISPATCH_HEALTH_MAX_AGE_SECONDS,
                )
                account = (
                    (await session.execute(queries.DISPATCH_SELECT_ACCOUNT, params))
                    .mappings()
                    .one_or_none()
                )
                if account is None:
                    return None
                attempt_id, message_id, event_id = uuid4(), uuid4(), uuid4()
                params.update(
                    account_id=account["id"],
                    credential_id=account["credential_id"],
                    attempt_id=attempt_id,
                    reservation_id=uuid4(),
                    model_id=generation["model_id"],
                    operation=generation["operation"],
                    external_key=str(attempt_id),
                    state_version=generation["state_version"],
                )
                # Construct the validated wire contract before changing capacity.
                command = SubmitCommand(
                    schema_version=1,
                    message_id=message_id,
                    type="attempt.submit",
                    occurred_at=datetime.now(UTC),
                    correlation_id=generation_id,
                    generation_id=generation_id,
                    attempt_id=attempt_id,
                    provider=route.provider,
                    account_id=account["id"],
                    fence=1,
                    payload=SubmitPayload(
                        operation=generation["operation"],
                        external_model_id=route.external_model_id,
                        payload=generation["request_payload"],
                    ),
                )
                if (
                    await session.execute(queries.DISPATCH_RESERVE_ACCOUNT, params)
                ).scalar_one_or_none() is None:
                    return None
                await session.execute(queries.DISPATCH_INSERT_ATTEMPT, params)
                await session.execute(queries.DISPATCH_INSERT_RESERVATION, params)
                if (
                    await session.execute(
                        queries.PROVIDER_ESTIMATE_OUTBOX, {**params, "cost_event_id": uuid4()}
                    )
                ).scalar_one_or_none() is None:
                    raise DispatchUnavailable()
                version = (
                    await session.execute(queries.DISPATCH_UPDATE_GENERATION, params)
                ).scalar_one_or_none()
                if version is None:
                    raise DispatchUnavailable()  # roll back all preceding writes
                event = {
                    "event_id": str(event_id),
                    "schema_version": 1,
                    "generation_id": str(generation_id),
                    "attempt_id": str(attempt_id),
                    "status": "dispatched",
                    "state_version": version,
                }
                await session.execute(
                    queries.DISPATCH_EVENT,
                    {**params, "id": event_id, "state_version": version, "payload": event},
                )
                await session.execute(
                    queries.DISPATCH_OUTBOX,
                    {
                        **params,
                        "id": event_id,
                        "event_type": "generation.dispatched",
                        "exchange": "generation.events.v1",
                        "routing_key": "generation.dispatched",
                        "payload": event,
                    },
                )
                await session.execute(
                    queries.DISPATCH_OUTBOX,
                    {
                        **params,
                        "id": message_id,
                        "event_type": "attempt.submit",
                        "exchange": "generation.commands.v1",
                        "routing_key": f"generation.{route.provider}.v1",
                        "payload": command.model_dump(mode="json"),
                    },
                )
                return DispatchReservation(
                    generation_id=generation_id, attempt_id=attempt_id, account_id=account["id"]
                )
        except (SQLAlchemyError, ValueError):
            raise DispatchUnavailable() from None

    async def defer(self, *, generation_id: UUID, delay: int) -> None:
        async with self._sessions.transaction() as session:
            await session.execute(
                queries.DISPATCH_DEFER, {"generation_id": generation_id, "delay": delay}
            )
