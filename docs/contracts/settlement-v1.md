# Generation settlement v1

Internal operator-only PostgreSQL transaction. No public or worker settlement endpoint.

```sh
uv run --package ai-api ai-settle-once
```

The command reads `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_CORE_USER`, and
`POSTGRES_CORE_PASSWORD` from the existing infrastructure environment. It needs no
Redis, RabbitMQ, provider credentials or S3 connection. It considers up to 20 eligible successful or terminal-failure generations per
invocation and commits one transaction per candidate (`settled=N`).

## Preconditions and transaction

A successful normalized provider poll and a complete immutable receipt batch for
an uploading attempt's current fence must exist. Receipts must match the server
owner, generation, attempt, expected output count, contiguous indices, MIME type,
deterministic object keys and SHA-256 digest length; the aggregate byte limit is
64 MiB. The trusted staging service has already validated and stored the bytes.
Settlement does not fetch or independently revalidate bytes from S3.

The operator transaction first locks the owner's wallet, then the generation and
attempt. It revalidates all receipt metadata, locks the provider account, releases
the matching held provider reservation and decrements its slot and reserved cost,
creates ready assets, marks the attempt `succeeded` and generation `completed`,
and appends `generation.completed` to events and outbox. In that same transaction,
WalletService captures the original quoted hold and writes `settle:{generation_id}`
to the immutable ledger. A failed financial operation rolls back all PostgreSQL
changes. Existing committed completions are no-ops. The media claim path cannot reacquire an attempt that already has current-fence receipts.

Once receipts are committed, expiry of the worker lease does not prevent trusted
core settlement. The provider's last balance observation is invalidated on release;
new dispatch must wait for a fresh trusted balance. Estimated cost is not copied
into actual cost, and no external credit refund is asserted.

## Confirmed failed or cancelled generation

The same command can release a user hold for a `needs_reconciliation` generation
with a live `unknown` attempt only when the known, submitted external task has
an immutable current-fence poll observation of `failed` or `cancelled` with zero
results. The attempt and generation error codes must agree with that observation.
Any previous successful observation or media receipt for this generation blocks
release; WalletService also rejects an existing ready output. A lost submit
response, a timeout, missing or stale observations and `unknown` provider status
are not evidence of failure and remain held. The worker reports normalized states;
real provider adapters must map only definitive terminal statuses to FAILED or
CANCELLED, never transport errors or ambiguous statuses.

The same wallet-first transaction locks the generation and attempt, revalidates
evidence, releases the held account reservation and slot, invalidates the account
balance observation, marks the attempt and generation `failed` or `cancelled`,
records a terminal event and outbox entry, and uses WalletService.release to
return the original quoted user credits. No assets are created and no actual
provider spend or refund is inferred. The same `settle:{generation_id}` ledger key
excludes a second release or a conflicting capture; failures roll back all changes.
No new migration is required.

## Limits and recovery

A missing or invalid receipt cannot be used to capture a hold. Inconsistent
receipts or financial state stop the current invocation with a nonzero exit code;
previous individually committed candidates remain complete. Operator investigation
is necessary for inconsistent rows. No automatic release for unknown provider results, queued expiry, user-requested
cancellation without a definitive upstream result, or contradictory evidence is introduced. No public asset download URL, worker-to-core media
transport, S3 orphan cleanup, or production scheduler is introduced. No schema
change is needed; existing migration 0022 provides the receipts.

## Checks

`tests/test_settlement.py` exercises receipt metadata, transaction ordering,
replays and rollback through mocked session/UoW boundaries. The opt-in
`tests/test_dispatcher_postgresql_integration.py` scenario exercises concurrent
completion and a single capture on disposable migrated PostgreSQL using fixture
receipts (not live S3 uploads), and concurrent release for failed/cancelled
observations versus retained holds for unknown outcomes. Configure `TEST_BILLING_DATABASE_URL` to run it.
