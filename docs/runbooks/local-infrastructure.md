# Local infrastructure (stage 01)

Requirements: Docker Compose v2, uv, Python 3.12 and registry access. The
following steps require a real lockfile; this snapshot does not contain one.

1. `uv python install 3.12`, `uv lock --python 3.12`, `uv sync --locked --all-packages`.
   Review and commit the generated `uv.lock`; never fabricate it.
2. Have an authorized local launcher inject eight independent bootstrap secrets
   into the environment of the command process: `POSTGRES_BOOTSTRAP_PASSWORD`,
   `POSTGRES_CORE_PASSWORD`, `POSTGRES_MIGRATION_PASSWORD`,
   `REDIS_AUTH_PASSWORD`, `REDIS_RUNTIME_PASSWORD`, `RABBITMQ_PASSWORD`,
   `CLICKHOUSE_PASSWORD`, `S3_SECRET_KEY`. Each must be at least 32 characters
   of the base64url/hex alphabet; retain the same values for persistent dev
   volumes through an approved external secret source. Do not save them in
   `.env`, a shell history command, application files or repository. Privileged
   Docker operators can inspect container environments; local injection is not
   a production workload identity.
3. `make infra-up`. This validates the settings without printing values, creates
   `generation-network` if absent, and starts the six infrastructure containers.
   Wait for their startup health or inspect status without printing rendered
   Compose configuration (which can contain secrets).
4. `make migrate` applies the first two revisions using the migration role.
   Then `make api-up`, then `curl -fsS http://127.0.0.1:8000/health/live` and
   `curl -fsS http://127.0.0.1:8000/health/ready`. Control is private (port 8001).
5. `make infra-smoke` after all infrastructure is started. It exits nonzero if
   any probe fails; output contains only component names and OK/FAILED. S3
   smoke creates and removes a unique disposable bucket; use local dev only.
6. `make infra-down` preserves named volumes. Never delete persistent volumes
   as a normal restart; credentials supplied at initialization must match the
   persisted roles. Rotation requires an explicit database/identity procedure.

Acceptance still needed: verify image pulls, Compose config and build, smoke
against real infrastructure, restart persistence, network isolation, and
readiness failure/recovery. Verify Redis SIGTERM, AOF restoration, PostgreSQL
roles and broker confirm/unroutable semantics. Before migration the core role
has only CONNECT; the first two revisions grant specific table permissions.
