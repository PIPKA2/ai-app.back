"""Opt-in disposable migrated PostgreSQL: concurrent reservations and pinned cost."""

import asyncio
import json
import os
from decimal import Decimal
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.repositories.attempt_claims import AttemptClaimRepository
from ai_api.datasources.postgresql.repositories.catalog_admin import CatalogAdminRepository
from ai_api.datasources.postgresql.repositories.dispatcher import DispatchRepository
from ai_api.datasources.postgresql.repositories.polling import PostgreSQLPolling
from ai_api.datasources.postgresql.repositories.provider_admin import ProviderAdminRepository
from ai_api.datasources.postgresql.repositories.reconciliation_admin import ReconciliationRepository
from ai_api.datasources.postgresql.repositories.reserved_recovery import PostgreSQLReservedRecovery
from ai_api.datasources.postgresql.repositories.submit_intents import PostgreSQLSubmitIntents
from ai_api.datasources.postgresql.repositories.submit_receipts import PostgreSQLSubmitReceipts
from ai_api.errors.attempt_claims import PollReceiptDenied, SubmitIntentDenied, SubmitReceiptDenied
from ai_api.errors.catalog_admin import CatalogConflict
from ai_api.errors.provider_accounts import ProviderAccountConflict
from ai_api.errors.support_admin import ManualReconciliationConflict
from ai_api.services.outbox import OutboxRelay
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.outbox import OutboxMessage
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.dtos.support_admin import ReconciliationRequest
from ai_api.types.enums.catalog_admin import CatalogResource
from ai_api.types.enums.providers import ProviderAccountStatus
from ai_types.dtos.v1.analytics import ProviderCostEvent
from ai_types.dtos.v1.attempts import SubmitIntentRequest, SubmitReceiptRequest
from ai_types.dtos.v1.messages import SubmitCommand
from ai_types.dtos.v1.polling import PollReceiptRequest
from ai_types.dtos.v1.registry import InstanceLease
from ai_types.enums.claims import ClaimDisposition
from ai_types.enums.polling import PollState
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from libs.datasources.postgresql.session import PostgreSQLSessionFactory


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("TEST_BILLING_DATABASE_URL"), reason="disposable PG not configured"
)
@pytest.mark.parametrize(
    "confirm_submission, terminal_state, stress",
    [
        (False, None, False),
        (True, PollState.SUCCEEDED, False),
        (True, PollState.FAILED, False),
        (True, PollState.CANCELLED, False),
        (True, PollState.UNKNOWN, False),
        (False, None, True),
    ],
)
async def test_concurrent_dispatch_respects_provider_limit_and_account_capacity(
    confirm_submission, terminal_state, stress
):
    engine = create_async_engine(os.environ["TEST_BILLING_DATABASE_URL"])
    repository = DispatchRepository(sessions=PostgreSQLSessionFactory(engine=engine))
    user, wallet, model, price, provider, route, account, credential, identity = (
        uuid4() for _ in range(9)
    )
    slug = f"test-{provider.hex}"
    schema = {
        "type": "object",
        "properties": {"prompt": {"type": "string"}},
        "required": ["prompt"],
        "additionalProperties": False,
    }
    manifest = {
        "provider": slug,
        "protocol_version": 1,
        "manifest_version": 1,
        "models": [
            {
                "external_model_id": "fixture",
                "operation": "text-to-video",
                "input_schema": schema,
                "output_schema": {},
            }
        ],
    }
    params = dict(
        user=user,
        wallet=wallet,
        model=model,
        price=price,
        provider=provider,
        route=route,
        account=account,
        credential=credential,
        identity=identity,
        slug=slug,
        email=f"{user}@example.test",
        schema=json.dumps(schema),
        pricing=json.dumps({"credits": 30}),
        manifest=json.dumps(manifest),
        digest="a" * 64,
        nonce=b"\x00" * 12,
        ciphertext=b"fixture-not-a-secret",
    )
    ids = [uuid4() for _ in range(100 if stress else 10)]
    capacity = 3 if stress else 1
    params.update(reserved=30 * len(ids), capacity=capacity, account_slots=3 if stress else 2)
    try:
        async with engine.begin() as conn:
            for stmt in (
                "INSERT INTO identity.user_accounts(id,email,role) VALUES "
                "(:user,:email,'admin')",
                "INSERT INTO billing.user_wallets(id,user_id,reserved_balance) VALUES "
                "(:wallet,:user,:reserved)",
                "INSERT INTO providers.providers(id,slug,display_name,enabled) VALUES "
                "(:provider,:slug,'Fixture',true)",
                "INSERT INTO catalog.models(id,slug,display_name) VALUES (:model,:slug,'Fixture')",
                "INSERT INTO security.service_identities(id,provider_id,name,workload_subject) "
                "VALUES (:identity,:provider,'Fixture',:slug)",
                "INSERT INTO "
                "catalog.provider_manifests(provider_id,manifest_version,manifest_digest,"
                "manifest,discovered_by) VALUES (:provider,1,:digest,CAST(:manifest AS "
                "jsonb),:identity)",
                "INSERT INTO "
                "catalog.provider_models(id,provider_id,model_id,external_model_id,operation,"
                "input_schema,output_schema,enabled,manifest_version) VALUES "
                "(:route,:provider,:model,'fixture','text-to-video',CAST(:schema AS "
                "jsonb),'{}',true,1)",
                "INSERT INTO "
                "billing.price_rules(id,model_id,operation,version,pricing,valid_from) VALUES "
                "(:price,:model,'text-to-video',1,CAST(:pricing AS jsonb),now())",
                "INSERT INTO "
                "providers.provider_accounts(id,provider_id,label,status,max_concurrent_tasks,"
                "balance,balance_unit,balance_checked_at,health_status,last_health_at) VALUES "
                "(:account,:provider,'Fixture','active',:account_slots,100,'VENDOR',"
                "now(),'healthy',now())",
                "INSERT INTO "
                "security.provider_credentials(id,account_id,auth_type,version,ciphertext,nonce,"
                "wrapped_dek,kek_id,status) VALUES "
                "(:credential,:account,'api_key',1,:ciphertext,:nonce,:ciphertext,'fixture',"
                "'active')",
                "INSERT INTO "
                "providers.account_model_access(account_id,provider_model_id,provider_id) "
                "VALUES (:account,:route,:provider)",
                "INSERT INTO providers.dispatch_limits(provider_id,max_active_tasks) VALUES "
                "(:provider,:capacity)",
                "INSERT INTO catalog.route_dispatch_costs(route_id,estimated_cost,cost_unit) "
                "VALUES (:route,1.5,'VENDOR')",
            ):
                await conn.execute(text(stmt), params)
            for generation_id in ids:
                values = {
                    **params,
                    "id": generation_id,
                    "key": str(generation_id),
                    "hold": uuid4(),
                    "snapshot": json.dumps(
                        {"credits": 30, "routes": [{"id": str(route), "manifest_digest": "a" * 64}]}
                    ),
                }
                await conn.execute(
                    text("""INSERT INTO generation.generations(id,user_id,model_id,operation,
                        requested_provider_id,
                    request_payload,request_hash,idempotency_key,status,price_rule_id,
                        quoted_price,price_snapshot,deadline_at)
                    VALUES (:id,:user,:model,'text-to-video',:provider,'{"prompt":"fixture"}',
                        :ciphertext,:key,'queued',:price,30,
                    CAST(:snapshot AS jsonb),now()+interval '1 hour')"""),
                    values,
                )
                await conn.execute(
                    text(
                        "INSERT INTO "
                        "billing.wallet_holds(id,wallet_id,generation_id,user_id,amount,status) "
                        "VALUES (:hold,:wallet,:id,:user,30,'held')"
                    ),
                    values,
                )
        (candidate,) = await repository.routes(generation_id=ids[0])
        # A stale balance must not reserve capacity, even when catalog policy is present.
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE providers.provider_accounts SET balance_checked_at=now()-interval "
                    "'1 hour' WHERE id=:account"
                ),
                params,
            )
        assert await repository.reserve(generation_id=ids[0], route=candidate) is None
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE providers.provider_accounts SET balance_checked_at=now() WHERE "
                    "id=:account"
                ),
                params,
            )
        # An active cooldown must override otherwise fresh healthy account data.
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE providers.provider_accounts SET "
                    "cooldown_until=now()+interval '5 minutes' WHERE id=:account"
                ),
                params,
            )
        blocked = await asyncio.gather(
            *(repository.reserve(generation_id=i, route=candidate) for i in ids[:10])
        )
        assert all(result is None for result in blocked)
        async with engine.begin() as conn:
            assert (
                await conn.execute(
                    text(
                        "SELECT active_tasks,reserved_balance FROM "
                        "providers.provider_accounts WHERE id=:account"
                    ),
                    params,
                )
            ).one() == (0, Decimal("0"))
            assert (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM generation.generation_attempts "
                        "WHERE account_id=:account"
                    ),
                    params,
                )
            ).scalar_one() == 0
            # Expire the cooldown without sleeping. The same jobs must now
            # be eligible again; existing capacity checks below prove it.
            await conn.execute(
                text(
                    "UPDATE providers.provider_accounts SET "
                    "cooldown_until=now()-interval '1 second', "
                    "balance_checked_at=now(),last_health_at=now() WHERE id=:account"
                ),
                params,
            )
        if stress:
            replicas = [
                DispatchRepository(sessions=PostgreSQLSessionFactory(engine=engine))
                for _ in range(5)
            ]

            async def reserve_batch(replica, batch):
                return await asyncio.gather(
                    *(replica.reserve(generation_id=i, route=candidate) for i in batch)
                )

            batches = await asyncio.gather(
                *(reserve_batch(replica, ids[i::5]) for i, replica in enumerate(replicas))
            )
            results = [result for batch in batches for result in batch if result is not None]
            # SKIP LOCKED can defer contenders even while capacity remains.
            # Verify the concurrent safety invariant, then model the next
            # dispatcher passes for deferred jobs after locks have cleared.
            assert 1 <= len(results) <= capacity
            reserved_ids = {result.generation_id for result in results}
            for generation_id in ids:
                if generation_id in reserved_ids:
                    continue
                reservation = await repository.reserve(
                    generation_id=generation_id, route=candidate
                )
                if reservation is not None:
                    results.append(reservation)
                    reserved_ids.add(reservation.generation_id)
            assert len(results) == capacity
            assert len(reserved_ids) == capacity
            async with engine.connect() as conn:
                assert (
                    await conn.execute(
                        text(
                            "SELECT active_tasks,reserved_balance FROM "
                            "providers.provider_accounts WHERE id=:account"
                        ),
                        params,
                    )
                ).one() == (3, Decimal("4.5"))
                assert (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM generation.account_reservations "
                            "WHERE account_id=:account AND status='held'"
                        ),
                        params,
                    )
                ).scalar_one() == 3
                assert (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM generation.generation_attempts "
                            "WHERE account_id=:account"
                        ),
                        params,
                    )
                ).scalar_one() == 3
            return
        results = await asyncio.gather(
            *(repository.reserve(generation_id=i, route=candidate) for i in ids)
        )
        assert sum(result is not None for result in results) == 1
        async with engine.connect() as conn:
            account_state = (
                await conn.execute(
                    text(
                        "SELECT active_tasks,reserved_balance FROM providers.provider_accounts "
                        "WHERE id=:account"
                    ),
                    params,
                )
            ).one()
            assert account_state == (1, Decimal("1.5"))
            count = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM generation.account_reservations WHERE "
                        "account_id=:account AND status='held'"
                    ),
                    params,
                )
            ).scalar_one()
            assert count == 1
            result = next(r for r in results if r is not None)
            events = (
                (
                    await conn.execute(
                        text("SELECT event_type FROM integration.outbox WHERE aggregate_id=:id"),
                        {"id": result.generation_id},
                    )
                )
                .scalars()
                .all()
            )
            assert sorted(events) == ["attempt.submit", "generation.dispatched"]
            cost = (
                await conn.execute(
                    text("""
                        SELECT o.id, o.aggregate_id, o.event_type, o.exchange_name,
                               o.routing_key, o.payload, o.created_at
                        FROM integration.outbox o JOIN billing.provider_cost_events c
                            ON c.id = o.id
                        WHERE c.attempt_id = :attempt
                    """),
                    {"attempt": result.attempt_id},
                )
            ).mappings().one()
            fact = ProviderCostEvent.model_validate_json(
                OutboxRelay._body(OutboxMessage(**dict(cost)))
            )
            assert fact.amount == Decimal("1.5") and fact.unit == "VENDOR"
            assert fact.cost_kind == "estimate" and fact.provider_id == provider
            assert fact.generation_id == result.generation_id
            assert (
                await repository.reserve(generation_id=result.generation_id, route=candidate)
                is None
            )
            payload = (
                await conn.execute(
                    text(
                        "SELECT payload FROM integration.outbox WHERE aggregate_id=:id AND "
                        "event_type='attempt.submit'"
                    ),
                    {"id": result.generation_id},
                )
            ).scalar_one()
        command = SubmitCommand.model_validate(payload)
        service = ServiceIdentity(id=identity, provider_id=provider, provider=slug, auth_version=1)
        claims = AttemptClaimRepository(sessions=PostgreSQLSessionFactory(engine=engine))
        leases = [
            InstanceLease(
                instance_id=uuid4(),
                service_id=identity,
                provider=slug,
                adapter_version="1.0",
                manifest_version=1,
                manifest_digest="a" * 64,
                auth_version=1,
                ready=True,
                draining=False,
            )
            for _ in range(10)
        ]
        tampered = command.model_copy(update={"account_id": uuid4()})
        assert (
            await claims.claim(identity=service, lease=leases[0], command=tampered)
            is ClaimDisposition.REJECT
        )
        outcomes = await asyncio.gather(
            *(claims.claim(identity=service, lease=lease, command=command) for lease in leases)
        )
        assert outcomes.count(ClaimDisposition.CLAIMED) == 1
        assert outcomes.count(ClaimDisposition.DUPLICATE) == 9
        winner = leases[outcomes.index(ClaimDisposition.CLAIMED)]
        async with engine.connect() as conn:
            owner = (
                await conn.execute(
                    text(
                        "SELECT worker_instance_id,worker_service_id,status FROM "
                        "generation.generation_attempts WHERE id=:id"
                    ),
                    {"id": result.attempt_id},
                )
            ).one()
            assert owner == (str(winner.instance_id), identity, "reserved")
            assert (
                await conn.execute(
                    text("SELECT count(*) FROM integration.inbox WHERE message_id=:id"),
                    {"id": command.message_id},
                )
            ).scalar_one() == 1
        assert (
            await claims.claim(identity=service, lease=leases[-1], command=command)
            is ClaimDisposition.DUPLICATE
        )
        intents = PostgreSQLSubmitIntents(sessions=PostgreSQLSessionFactory(engine=engine))
        intent = SubmitIntentRequest(
            generation_id=result.generation_id,
            attempt_id=result.attempt_id,
            instance_id=winner.instance_id,
            fence=command.fence,
        )
        # The winner crashed before durable submit intent. Recovery must not
        # create a second attempt, release either hold or grant the old fence.
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE generation.generation_attempts SET lease_expires_at=now()-interval "
                    "'1 second' WHERE id=:id"
                ),
                {"id": result.attempt_id},
            )
        recovery = PostgreSQLReservedRecovery(sessions=PostgreSQLSessionFactory(engine=engine))
        await asyncio.gather(*(recovery.recover_expired(limit=100) for _ in range(10)))
        with pytest.raises(SubmitIntentDenied):
            await intents.begin(identity=service, lease=winner, request=intent)
        async with engine.connect() as conn:
            recovered = (
                await conn.execute(
                    text(
                        "SELECT payload FROM integration.outbox WHERE aggregate_id=:id AND "
                        "event_type='attempt.submit' AND (payload->>'fence')::bigint=2"
                    ),
                    {"id": result.generation_id},
                )
            ).scalar_one()
            assert (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM generation.generation_attempts WHERE "
                        "generation_id=:id"
                    ),
                    {"id": result.generation_id},
                )
            ).scalar_one() == 1
            assert (
                await conn.execute(
                    text(
                        "SELECT active_tasks,reserved_balance FROM providers.provider_accounts "
                        "WHERE id=:account"
                    ),
                    params,
                )
            ).one() == (1, Decimal("1.5"))
            assert (
                await conn.execute(
                    text("SELECT status FROM billing.wallet_holds WHERE generation_id=:id"),
                    {"id": result.generation_id},
                )
            ).scalar_one() == "held"
        assert (
            await claims.claim(identity=service, lease=winner, command=command)
            is ClaimDisposition.DUPLICATE
        )
        original_command = command
        command = SubmitCommand.model_validate(recovered)
        assert (
            command.attempt_id == original_command.attempt_id
            and command.message_id != original_command.message_id
        )
        assert command.fence == original_command.fence + 1
        winner = next(lease for lease in leases if lease.instance_id != winner.instance_id)
        assert (
            await claims.claim(identity=service, lease=winner, command=command)
            is ClaimDisposition.CLAIMED
        )
        intent = SubmitIntentRequest(
            generation_id=result.generation_id,
            attempt_id=result.attempt_id,
            instance_id=winner.instance_id,
            fence=command.fence,
        )
        permissions = await asyncio.gather(
            *(intents.begin(identity=service, lease=winner, request=intent) for _ in range(10)),
            return_exceptions=True,
        )
        assert permissions.count(str(result.attempt_id)) == 1
        assert sum(isinstance(item, SubmitIntentDenied) for item in permissions) == 9
        if confirm_submission:
            receipts = PostgreSQLSubmitReceipts(sessions=PostgreSQLSessionFactory(engine=engine))
            receipt = SubmitReceiptRequest(**intent.model_dump(), external_task_id=str(uuid4()))
            confirmations = await asyncio.gather(
                *(
                    receipts.record(identity=service, lease=winner, request=receipt)
                    for _ in range(10)
                )
            )
            assert confirmations.count(True) == 1 and confirmations.count(False) == 9
            with pytest.raises(SubmitReceiptDenied):
                await receipts.record(
                    identity=service,
                    lease=winner,
                    request=receipt.model_copy(update={"external_task_id": "conflicting-task"}),
                )
            async with engine.connect() as conn:
                state = (
                    await conn.execute(
                        text(
                            "SELECT status,external_task_id,next_poll_at IS NOT NULL FROM "
                            "generation.generation_attempts WHERE id=:id"
                        ),
                        {"id": result.attempt_id},
                    )
                ).one()
                assert state == ("processing", receipt.external_task_id, True)
                assert (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM generation.generation_events WHERE "
                            "generation_id=:id AND event_type='generation.processing'"
                        ),
                        {"id": result.generation_id},
                    )
                ).scalar_one() == 1
                assert (
                    await conn.execute(
                        text("SELECT status FROM billing.wallet_holds WHERE generation_id=:id"),
                        {"id": result.generation_id},
                    )
                ).scalar_one() == "held"
            # No admin operation may disable an account/provider with a held
            # remote job. Draining still permits the known-task polling path.
            admin = AuthenticatedUser(
                user=UserAccount(id=user, email=params["email"], role="admin", status="active"),
                session=SessionIdentity(user_id=user, session_id=uuid4(), auth_version=0),
            )
            sessions = PostgreSQLSessionFactory(engine=engine)
            accounts = ProviderAdminRepository(sessions=sessions)
            catalog = CatalogAdminRepository(sessions=sessions)
            for status in (ProviderAccountStatus.PENDING, ProviderAccountStatus.DISABLED):
                with pytest.raises(ProviderAccountConflict):
                    await accounts.set_status(actor=admin, account_id=account, status=status)
            with pytest.raises(CatalogConflict):
                await catalog.set_enabled(
                    actor=admin, resource=CatalogResource.PROVIDER,
                    resource_id=provider, enabled=False,
                )
            await accounts.set_status(
                actor=admin, account_id=account, status=ProviderAccountStatus.DRAINING
            )
            assert await repository.reserve(
                generation_id=next(item for item in ids if item != result.generation_id),
                route=candidate,
            ) is None
            polling = PostgreSQLPolling(sessions=PostgreSQLSessionFactory(engine=engine))
            assert await polling.claim(identity=service, lease=winner) is None
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE generation.generation_attempts SET "
                        "lease_expires_at=now()-interval '1 second', "
                        "next_poll_at=now()-interval '1 second' WHERE id=:id"
                    ),
                    {"id": result.attempt_id},
                )
            poll_claims = await asyncio.gather(
                *(polling.claim(identity=service, lease=lease) for lease in leases)
            )
            assert sum(item is not None for item in poll_claims) == 1
            poll = next(item for item in poll_claims if item is not None)
            poll_winner = leases[poll_claims.index(poll)]
            assert (
                poll.fence == command.fence + 1
                and poll.external_task_id == receipt.external_task_id
            )
            # Expire a read-only claim; another worker may re-poll the same known task.
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE generation.generation_attempts SET "
                        "lease_expires_at=now()-interval '1 second' WHERE id=:id"
                    ),
                    {"id": result.attempt_id},
                )
            new_winner = next(
                lease for lease in leases if lease.instance_id != poll_winner.instance_id
            )
            next_poll = await polling.claim(identity=service, lease=new_winner)
            assert next_poll is not None and next_poll.fence == poll.fence + 1

            def observation(claim):
                return PollReceiptRequest(
                    generation_id=claim.generation_id,
                    attempt_id=claim.attempt_id,
                    instance_id=claim.instance_id,
                    fence=claim.fence,
                    state=terminal_state,
                    result_count=int(terminal_state is PollState.SUCCEEDED),
                )

            with pytest.raises(PollReceiptDenied):
                await polling.record(identity=service, lease=poll_winner, request=observation(poll))
            observations = await asyncio.gather(
                *(
                    polling.record(
                        identity=service, lease=new_winner, request=observation(next_poll)
                    )
                    for _ in range(10)
                )
            )
            assert observations.count(True) == 1 and observations.count(False) == 9
            if terminal_state is not PollState.SUCCEEDED:
                from ai_api.datasources.postgresql.uow import SettlementUnitOfWorkFactory
                from ai_api.services.settlement import SettlementService
                from ai_api.types.dataclasses.settlement import SettlementCandidate
                from ai_api.types.enums.generation import GenerationStatus

                uow = SettlementUnitOfWorkFactory(sessions=PostgreSQLSessionFactory(engine=engine))
                settlement = SettlementService(uow=uow)
                candidate = SettlementCandidate(
                    generation_id=result.generation_id,
                    user_id=user,
                    status=GenerationStatus.NEEDS_RECONCILIATION,
                )
                known_failure = terminal_state in (PollState.FAILED, PollState.CANCELLED)
                async with engine.connect() as conn:
                    assert (
                        await conn.execute(
                            text("SELECT status FROM generation.generations WHERE id=:id"),
                            {"id": result.generation_id},
                        )
                    ).scalar_one() == "needs_reconciliation"
                    assert (
                        await conn.execute(
                            text("SELECT status FROM billing.wallet_holds WHERE generation_id=:id"),
                            {"id": result.generation_id},
                        )
                    ).scalar_one() == "held"
                # Candidate discovery must exclude unknown provider observations.
                due = await uow.due(limit=1000)
                assert (candidate in due) is known_failure
                releases = await asyncio.gather(
                    *(settlement.release(candidate=candidate) for _ in range(10))
                )
                assert releases.count(True) == int(known_failure)
                assert releases.count(False) == 10 - int(known_failure)
                async with engine.connect() as conn:
                    status = terminal_state.value if known_failure else "needs_reconciliation"
                    attempt_status = terminal_state.value if known_failure else "unknown"
                    assert (
                        await conn.execute(
                            text("SELECT status FROM generation.generations WHERE id=:id"),
                            {"id": result.generation_id},
                        )
                    ).scalar_one() == status
                    assert (
                        await conn.execute(
                            text(
                                "SELECT status, actual_cost FROM generation.generation_attempts "
                                "WHERE id=:id"
                            ),
                            {"id": result.attempt_id},
                        )
                    ).one() == (attempt_status, None)
                    if known_failure:
                        assert (
                            await conn.execute(
                                text(
                                    "SELECT worker_service_id, worker_auth_version, "
                                    "worker_instance_id, lease_expires_at "
                                    "FROM generation.generation_attempts WHERE id=:id"
                                ),
                                {"id": result.attempt_id},
                            )
                        ).one() == (None, None, None, None)
                    assert (
                        await conn.execute(
                            text("SELECT status FROM billing.wallet_holds WHERE generation_id=:id"),
                            {"id": result.generation_id},
                        )
                    ).scalar_one() == ("released" if known_failure else "held")
                    assert (
                        await conn.execute(
                            text(
                                "SELECT available_balance,reserved_balance FROM "
                                "billing.user_wallets WHERE id=:wallet"
                            ),
                            params,
                        )
                    ).one() == ((30, 270) if known_failure else (0, 300))
                    assert (
                        await conn.execute(
                            text(
                                "SELECT active_tasks,reserved_balance FROM "
                                "providers.provider_accounts WHERE id=:account"
                            ),
                            params,
                        )
                    ).one() == ((0, 0) if known_failure else (1, Decimal("1.5")))
                    assert (
                        await conn.execute(
                            text(
                                "SELECT status FROM generation.account_reservations WHERE "
                                "attempt_id=:id"
                            ),
                            {"id": result.attempt_id},
                        )
                    ).scalar_one() == ("released" if known_failure else "held")
                    assert (
                        await conn.execute(
                            text("SELECT count(*) FROM generation.assets WHERE generation_id=:id"),
                            {"id": result.generation_id},
                        )
                    ).scalar_one() == 0
                    assert (
                        await conn.execute(
                            text(
                                "SELECT count(*) FROM billing.wallet_ledger WHERE "
                                "generation_id=:id AND entry_type='release'"
                            ),
                            {"id": result.generation_id},
                        )
                    ).scalar_one() == int(known_failure)
                    assert (
                        await conn.execute(
                            text(
                                "SELECT count(*) FROM integration.outbox WHERE aggregate_id=:id "
                                "AND event_type IN ('generation.failed','generation.cancelled')"
                            ),
                            {"id": result.generation_id},
                        )
                    ).scalar_one() == int(known_failure)
                if not known_failure:
                    async with engine.connect() as conn:
                        version = (
                            await conn.execute(
                                text(
                                    "SELECT state_version FROM generation.generations WHERE id=:id"
                                ),
                                {"id": result.generation_id},
                            )
                        ).scalar_one()
                    operator = ReconciliationRepository(sessions=sessions)
                    recovery = ReconciliationRequest(
                        action="resume_polling", expected_fence=next_poll.fence,
                        expected_state_version=version, evidence_ref=uuid4(),
                        evidence_sha256="a" * 64,
                    )
                    resumed = await operator.resume_polling(
                        actor=admin, attempt_id=result.attempt_id, request=recovery
                    )
                    assert resumed.fence == next_poll.fence + 1
                    with pytest.raises(ManualReconciliationConflict):
                        await operator.resume_polling(
                            actor=admin, attempt_id=result.attempt_id, request=recovery
                        )
                    reclaimed = await polling.claim(identity=service, lease=new_winner)
                    assert reclaimed.external_task_id == receipt.external_task_id
                    assert reclaimed.fence == resumed.fence + 1
                return
            async with engine.connect() as conn:
                assert (
                    await conn.execute(
                        text("SELECT status FROM generation.generations WHERE id=:id"),
                        {"id": result.generation_id},
                    )
                ).scalar_one() == "uploading"
                assert (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM generation.poll_observations WHERE attempt_id=:id"
                        ),
                        {"id": result.attempt_id},
                    )
                ).scalar_one() == 1
                assert (
                    await conn.execute(
                        text("SELECT status FROM billing.wallet_holds WHERE generation_id=:id"),
                        {"id": result.generation_id},
                    )
                ).scalar_one() == "held"
                assert (
                    await conn.execute(
                        text(
                            "SELECT status FROM generation.account_reservations WHERE "
                            "attempt_id=:id"
                        ),
                        {"id": result.attempt_id},
                    )
                ).scalar_one() == "held"
            from ai_api.datasources.postgresql.repositories.media import PostgreSQLMediaClaims

            media = PostgreSQLMediaClaims(sessions=PostgreSQLSessionFactory(engine=engine))
            media_claims = await asyncio.gather(
                *(media.claim(identity=service, lease=lease) for lease in leases)
            )
            assert sum(item is not None for item in media_claims) == 1
            media_claim = next(item for item in media_claims if item is not None)
            assert media_claim.fence == next_poll.fence + 1
            assert (
                media_claim.result_count == 1
                and media_claim.external_task_id == receipt.external_task_id
            )
            media_winner = leases[media_claims.index(media_claim)]
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE generation.generation_attempts SET "
                        "lease_expires_at=now()-interval '1 second' WHERE id=:id"
                    ),
                    {"id": result.attempt_id},
                )
            renewed = await media.claim(
                identity=service,
                lease=next(
                    lease for lease in leases if lease.instance_id != media_winner.instance_id
                ),
            )
            assert renewed is not None and renewed.fence == media_claim.fence + 1
            from ai_api.datasources.postgresql.repositories.media_staging import (
                PostgreSQLMediaStaging,
            )
            from ai_api.errors.attempt_claims import MediaClaimDenied
            from ai_storage.types.dataclasses.media import StoredMedia

            staging = PostgreSQLMediaStaging(sessions=PostgreSQLSessionFactory(engine=engine))
            renewed_winner = next(
                lease for lease in leases if lease.instance_id == renewed.instance_id
            )

            def stage_request(claim):
                return SubmitIntentRequest(
                    generation_id=claim.generation_id,
                    attempt_id=claim.attempt_id,
                    instance_id=claim.instance_id,
                    fence=claim.fence,
                )

            with pytest.raises(MediaClaimDenied):
                await staging.authorize(
                    identity=service, lease=media_winner, request=stage_request(media_claim)
                )
            request = stage_request(renewed)
            target = await staging.authorize(
                identity=service, lease=renewed_winner, request=request
            )
            stored = (
                StoredMedia(
                    key=(
                        f"users/{target.user_id}/generations/{request.generation_id}/"
                        f"attempts/{request.attempt_id}/0.mp4"
                    ),
                    content_type="video/mp4",
                    size=82,
                    sha256="a" * 64,
                ),
            )
            records = await asyncio.gather(
                *(
                    staging.record(
                        identity=service,
                        lease=renewed_winner,
                        request=request,
                        target=target,
                        stored=stored,
                    )
                    for _ in range(10)
                )
            )
            assert records.count(True) == 1 and records.count(False) == 9
            async with engine.connect() as conn:
                assert (
                    await conn.execute(
                        text("SELECT count(*) FROM generation.media_receipts WHERE attempt_id=:id"),
                        {"id": result.attempt_id},
                    )
                ).scalar_one() == 1
                assert (
                    await conn.execute(
                        text("SELECT status FROM billing.wallet_holds WHERE generation_id=:id"),
                        {"id": result.generation_id},
                    )
                ).scalar_one() == "held"
                assert (
                    await conn.execute(
                        text("SELECT count(*) FROM generation.assets WHERE generation_id=:id"),
                        {"id": result.generation_id},
                    )
                ).scalar_one() == 0
            from ai_api.datasources.postgresql.uow import SettlementUnitOfWorkFactory
            from ai_api.services.settlement import SettlementService
            from ai_api.types.dataclasses.settlement import SettlementCandidate

            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE generation.generation_attempts SET "
                        "lease_expires_at=now()-interval '1 second' WHERE id=:id"
                    ),
                    {"id": result.attempt_id},
                )
            assert await media.claim(identity=service, lease=renewed_winner) is None
            settlement = SettlementService(
                uow=SettlementUnitOfWorkFactory(sessions=PostgreSQLSessionFactory(engine=engine))
            )
            settled = SettlementCandidate(generation_id=result.generation_id, user_id=user)
            results = await asyncio.gather(
                *(settlement.complete(candidate=settled) for _ in range(10))
            )
            assert results.count(True) == 1 and results.count(False) == 9
            async with engine.connect() as conn:
                assert (
                    await conn.execute(
                        text("SELECT status FROM generation.generations WHERE id=:id"),
                        {"id": result.generation_id},
                    )
                ).scalar_one() == "completed"
                assert (
                    await conn.execute(
                        text(
                            "SELECT status,actual_cost FROM generation.generation_attempts "
                            "WHERE id=:id"
                        ),
                        {"id": result.attempt_id},
                    )
                ).one() == ("succeeded", None)
                assert (
                    await conn.execute(
                        text(
                            "SELECT worker_service_id, worker_auth_version, worker_instance_id, "
                            "lease_expires_at FROM generation.generation_attempts WHERE id=:id"
                        ),
                        {"id": result.attempt_id},
                    )
                ).one() == (None, None, None, None)
                assert (
                    await conn.execute(
                        text(
                            "SELECT status,captured_amount FROM billing.wallet_holds WHERE "
                            "generation_id=:id"
                        ),
                        {"id": result.generation_id},
                    )
                ).one() == ("captured", 30)
                assert (
                    await conn.execute(
                        text(
                            "SELECT available_balance,reserved_balance FROM "
                            "billing.user_wallets WHERE id=:wallet"
                        ),
                        params,
                    )
                ).one() == (0, 270)
                assert (
                    await conn.execute(
                        text(
                            "SELECT active_tasks,reserved_balance,balance_checked_at FROM "
                            "providers.provider_accounts WHERE id=:account"
                        ),
                        params,
                    )
                ).one() == (0, 0, None)
                assert (
                    await conn.execute(
                        text(
                            "SELECT status FROM generation.account_reservations WHERE "
                            "attempt_id=:id"
                        ),
                        {"id": result.attempt_id},
                    )
                ).scalar_one() == "released"
                for statement in (
                    "SELECT count(*) FROM generation.assets WHERE generation_id=:id AND "
                    "storage_state='ready'",
                    "SELECT count(*) FROM billing.wallet_ledger WHERE generation_id=:id AND "
                    "entry_type='capture'",
                    "SELECT count(*) FROM integration.outbox WHERE aggregate_id=:id AND "
                    "event_type='generation.completed'",
                ):
                    assert (
                        await conn.execute(text(statement), {"id": result.generation_id})
                    ).scalar_one() == 1
            from ai_api.datasources.postgresql.repositories.assets import PostgreSQLAssets

            assets = PostgreSQLAssets(sessions=PostgreSQLSessionFactory(engine=engine))
            records = await assets.list_for_generation(
                user_id=user, generation_id=result.generation_id
            )
            assert records is not None and len(records) == 1
            assert records[0].object_key == stored[0].key
            assert await assets.get(user_id=user, asset_id=records[0].id) == records[0]
            assert await assets.get(user_id=uuid4(), asset_id=records[0].id) is None
            assert (
                await assets.list_for_generation(
                    user_id=uuid4(), generation_id=result.generation_id
                )
                is None
            )
            async with engine.begin() as conn:
                await conn.execute(
                    text("UPDATE generation.assets SET deleted_at=now() WHERE id=:id"),
                    {"id": records[0].id},
                )
            assert await assets.get(user_id=user, asset_id=records[0].id) is None
            assert (
                await assets.list_for_generation(user_id=user, generation_id=result.generation_id)
                == ()
            )
            return
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE generation.generation_attempts SET lease_expires_at=now()-interval "
                    "'1 second' WHERE id=:id"
                ),
                {"id": result.attempt_id},
            )
        # Scope assertion to this fixture; a disposable database may contain other expired intents.
        assert await intents.quarantine_expired(limit=100) >= 1
        async with engine.connect() as conn:
            state = (
                await conn.execute(
                    text("SELECT status FROM generation.generations WHERE id=:id"),
                    {"id": result.generation_id},
                )
            ).scalar_one()
            assert state == "needs_reconciliation"
            attempt = (
                await conn.execute(
                    text("SELECT status FROM generation.generation_attempts WHERE id=:id"),
                    {"id": result.attempt_id},
                )
            ).scalar_one()
            assert attempt == "unknown"
            assert (
                await conn.execute(
                    text("SELECT status FROM billing.wallet_holds WHERE generation_id=:id"),
                    {"id": result.generation_id},
                )
            ).scalar_one() == "held"
            assert (
                await conn.execute(
                    text("SELECT status FROM generation.account_reservations WHERE attempt_id=:id"),
                    {"id": result.attempt_id},
                )
            ).scalar_one() == "held"
    finally:
        await engine.dispose()
