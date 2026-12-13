# Successful generation settlement v1

Internal operator-only PostgreSQL transaction. No public or worker settlement endpoint.

```sh
uv run --package ai-api ai-settle-once
```

The command reads `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_CORE_USER`, and
`POSTGRES_CORE_PASSWORD` from the existing infrastructure environment. It needs no
Redis, RabbitMQ, provider credentials or S3 connection. It considers up to 20
uploading generations per invocation and commits one transaction per candidate.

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

## Limits and recovery

A missing or invalid receipt cannot be used to capture a hold. Inconsistent
receipts or financial state stop the current invocation with a nonzero exit code;
previous individually committed candidates remain complete. Operator investigation
is necessary for inconsistent rows. No automatic release for unknown/failed
provider results is introduced. No public asset download URL, worker-to-core media
transport, S3 orphan cleanup, or production scheduler is introduced. No schema
change is needed; existing migration 0022 provides the receipts.

## Checks

`tests/test_settlement.py` exercises receipt metadata, transaction ordering,
replays and rollback through mocked session/UoW boundaries. The opt-in
`tests/test_dispatcher_postgresql_integration.py` scenario exercises concurrent
completion and a single capture on disposable migrated PostgreSQL using fixture
receipts (not live S3 uploads). Configure `TEST_BILLING_DATABASE_URL` to run it.
