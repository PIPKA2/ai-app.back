# ADR 0007 — Data ownership, provider accounts, and media storage

Status: accepted for implementation from the latest product requirements.

- PostgreSQL remains authoritative for user accounts, provider definitions,
  provider accounts, durable credentials, model access, subscriptions, payments,
  wallet holds/ledger, generation status/attempts, and asset metadata. No
  per-provider SQL tables: `providers.provider_accounts.provider_id` identifies
  the platform. `providers.account_model_access` is the many-to-many relation
  between provider accounts and provider model routes. Composite foreign keys
  prevent granting access across providers. User accounts are not mapped to
  shared external provider accounts; the dispatcher selects them per attempt.
- `subscriptions.plans` is versioned; `subscriptions.user_subscriptions` keeps
  current and historical subscription records, and `subscriptions.events`
  records idempotent transitions. MVP assumes one current subscription per user;
  entitlement requires a valid status AND an unexpired period. Payment provider
  webhooks and credit grants are later use cases, not implemented by the schema.
- Redis Auth exclusively stores live access/refresh tokens (external tokens are
  encrypted; platform sessions use opaque token digests when implemented).
  Permanent provider credentials stay encrypted in PostgreSQL. Initial external
  token storage is implemented with AES-GCM and separate TTLs and keys scoped to
  provider/account/credential version; no silent overwrite of an existing pair.
  Production key management, broker authorization and refresh rotation remain
  stage 07 work. Redis Runtime is separate and stores only transient routing state.
- ClickHouse contains only generation and worker-task telemetry. Earlier
  proposed ClickHouse billing/provider-cost projections are superseded by this
  restriction. Financial history, user-visible generation state, and actual
  provider costs remain in PostgreSQL. Replay preserves event ID and event time;
  deduplication is eventual, with FINAL or explicit dedup for exact queries.
  No secrets, prompts, media URLs, or payment/balance data in telemetry.
- Media bytes live in the private MinIO/S3 bucket `user-generations`; PostgreSQL
  stores object keys, user ownership, generation/attempt, output index, MIME,
  size, checksum, and storage state. Keys are derived from server-side UUIDs and
  a validated output format, never supplied by users. One output per attempt
  and output index. Download authorization and short-lived signed URLs, media
  streaming, validation, idempotent upload, and settlement remain stage 12.

## Deployment / validation

`make infra-up`, `make migrate`, `make clickhouse-migrate`, `make storage-init`
are explicit development jobs. They require a resolved uv.lock, Docker and
trusted runtime configuration. No application secrets are stored in files.
The local MinIO init refuses an unexpected bucket policy instead of removing
it. Production IAM, public access blocking and service credentials require
separate deployment configuration. Existing production buckets are not targets
of the local initialization script.

Stage 02 acceptance is still open until the remaining repository/ORM work and
live database tests pass. The added storage/analytics/token foundations do not
claim completion of stages 07, 12 or 13.
