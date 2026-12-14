# Local Mock pipeline — Stage 12 part 12 (partial)

The pipeline Compose profile adds control-runtime and mock-worker. Both are
explicitly opt-in, reuse existing images, and do not automatically restart.
Mock worker is restricted to generation-network; it receives no database,
S3 or provider-account secrets. The worker bootstrap and scoped broker URL
are injected at runtime. Mock upstream uses a test-only API key.

Before running:

1. Generate and review uv.lock as described in local-infrastructure.md, sync
   workspace packages and run tests. Build and start local infrastructure;
   apply all PostgreSQL migrations.
2. Provision dedicated RabbitMQ publisher and consumer identities, command
   and event exchanges, bound generation.mock.v1 quorum queue, finite delivery
   limit and DLQ. Verify ACLs and event routing. Do not use bootstrap admin
   credentials for runtime processes. Inject RUNTIME_RABBITMQ_USER,
   RUNTIME_RABBITMQ_PASSWORD and WORKER_BROKER_URL (URL-encoded credentials).
3. Provision an enabled mock service identity and inject WORKER_SERVICE_ID
   and WORKER_BOOTSTRAP_SECRET; never commit them. Approve its manifest,
   model routes, price and provider limits. Fund a disposable user wallet.
4. The stock Control resource factory still has no credential key provider.
   An injected test-only KEK adapter and valid encrypted mock account with
   current health/balance are required before submit. Configure Control media
   staging credentials, private bucket and isolated FFmpeg/Pillow decoder;
   these are not automatically provisioned by this profile. Gateway download
   signing requires separate read-only credentials and a reachable HTTPS origin.

After those gates are met, the intended launch command is:
    docker compose --env-file /dev/null --profile pipeline up -d --build control-runtime mock-worker

Do not treat container startup as end-to-end acceptance. The worker/runtime
currently have no independent readiness probe or continuous broker health gate.
Mock upstream has a liveness healthcheck; Control and RabbitMQ startup checks
are reused. Docker Compose configuration, builds, tests and live pipeline have
not been executed for this increment. Do not enable against production.
