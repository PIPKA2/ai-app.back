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
4. Use the explicit docker-compose.mock.yaml overlay with the development key
   ring, staging credentials and HTTPS read-only signer configuration below.
   Provision a valid encrypted mock account. The mock-health process refreshes
   eligible idle accounts. Initialize the private bucket and separate storage
   principals first. FFmpeg and Pillow are included in the API image; this is
   not a production decoder sandbox.

After those gates are met, the intended launch command is:
    make mock-config
    make mock-pipeline-up

Do not treat container startup as end-to-end acceptance. The worker/runtime
currently have no independent readiness probe or continuous broker health gate.
Mock upstream has a liveness healthcheck; Control and RabbitMQ startup checks
are reused. Docker Compose configuration, builds, tests and live pipeline have
not been executed for this increment. Do not enable against production.


## Local overlay settings

Export these three JSON environment values using a trusted local secret
injection mechanism. Shapes below contain placeholders, not usable secrets:

    MOCK_DEVELOPMENT_KEYS={"enabled":true,"active_key_id":"local-v1","keys":{"local-v1":"<64 hex characters>"}}
    MOCK_MEDIA_STAGING={"endpoint_url":"http://minio:9000","bucket":"user-generations","access_key":"<staging principal>","secret_key":"<secret>"}
    MOCK_ASSET_DOWNLOAD={"endpoint_url":"https://<reachable storage origin>","bucket":"user-generations","access_key":"<read-only principal>","secret_key":"<secret>"}

Keep the development ring identical across API, Control and mock-health.
Do not share staging/root credentials with the signer. Staging needs PutObject
and GetObject (HEAD/checksum verification) for its object prefix. Signer needs
GetObject only. Configure HTTPS routing to the private bucket origin; do not
replace it with plain HTTP or expose anonymous downloads. The overlay does
not provision these principals, the TLS endpoint or the bucket. Do not print
resolved Compose configuration; use config --quiet.

The startup target assumes infrastructure, migrations, bucket, broker
identities/topology and account/catalog provisioning are complete. It is not
an end-to-end test. The acceptance target exercises generation polling, asset download and ledger
assertions; the fresh-stack bootstrap prepares the catalog and account.

## Acceptance test

After provisioning the disposable stack and starting the pipeline, inject
E2E_MOCK_CONFIRM=disposable, E2E_ADMIN_EMAIL, E2E_ADMIN_PASSWORD and
E2E_STORAGE_ORIGIN (trusted HTTPS storage origin), then run `make e2e-mock`.
The Gateway defaults to http://127.0.0.1:8000; E2E_GATEWAY_URL accepts only
local HTTP origins. The script creates a fresh user, funds it using audited
adjustment, quotes paid mock image and video routes, sends concurrent idempotent requests,
polls completion, verifies both private assets and cross-tenant denial,
and checks history, wallet and exactly one hold/capture per generation. No token, signed URL or response body is printed.
It leaves test records for inspection. Use only disposable infrastructure.
This test requires pre-provisioned admin, mock route, worker and account,
S3 principals and HTTPS endpoint. It does not provision those resources.
Crash recovery, multi-worker capacity stress and hot-plug acceptance remain; concurrent admission alone does not prove capacity under load.
The script has not been executed against live infrastructure.


## Fresh disposable catalog bootstrap

After infrastructure, migrations, S3 and broker provisioning, start only API
and Control using the explicit mock overlay. Use an existing authorized test
administrator. Set E2E_MOCK_CONFIRM=disposable, E2E_ADMIN_EMAIL,
E2E_ADMIN_PASSWORD, MOCK_API_KEY and WORKER_BROKER_URL along with overlay
settings. The mock key must match the upstream fixture. Run make mock-bootstrap.

This is a one-shot fresh-stack helper, not an idempotent provisioning tool.
A partial failure leaves administrative records; inspect them and recover
explicitly instead of blindly retrying or resetting a database. It starts
worker and health containers with a newly provisioned service bootstrap secret
in the child environment. Docker operators can inspect container environment;
use only disposable infrastructure. Do not rerun a full compose startup with
empty worker credentials, which could recreate the worker.

The helper sets the provider dispatch limit to 2 and each route cost to 1
MOCK_CREDIT through the authenticated catalog PUT endpoints, grants model
access, publishes user prices of 10 credits, enables approved models/routes,
waits for the account to become active and starts control-runtime. These are
fixture settings, not production prices. Run make e2e-mock afterwards.
The script has not been executed against a live stack.


## One-command disposable acceptance

Use Docker Compose v2, Python 3.12, uv and OpenSSL. From a fresh checkout,
generate a real lockfile with make prepare-lock, review it and commit it.
Set E2E_MOCK_CONFIRM=disposable and supply MOCK_MINIO_IMAGE and
MOCK_MINIO_MC_IMAGE from a trusted registry (pin reviewed tags/digests).
Do not assume the old public MinIO images can still be pulled.
Then run make mock-acceptance.

The helper creates an independently named Compose project and external
worker network, generates fresh runtime secrets in process memory, provisions
PG migrations, private bucket, scoped MinIO principals, RabbitMQ identities
and topology, and loopback HTTPS on port 9443 using a temporary local CA.
It registers a user through the normal API, promotes only that user as
the first administrator with an audit entry in the isolated PG database,
provisions the catalog and account, then runs the live acceptance script.
No production stack or existing named volumes are reused. Ports 8000, 8002
and 9443 must be free. TLS files are temporary infrastructure keys, not
provider credentials; the local CA is trusted by the acceptance client only.
Docker operators can inspect container environment, so this is dev-only.

A successful run removes only its own disposable project and volumes/network.
On failure, the project name and stage are printed, the HTTPS service is
stopped, and other resources are left for investigation. Inspect with
docker ps --filter label=com.docker.compose.project=PROJECT and targeted
docker logs; do not dump environment/configuration or signed URLs. Generated
secrets are not exported to the parent shell, and the temporary CA is deleted;
the failed stack is not intended for reuse. Remove only resources bearing that
unique project label after inspection. Existing environments are not reset.

The launcher, policy setup and full Docker pipeline are unverified on a live
stack in this repository increment. Failure-injection acceptance and real
registry image access remain release gates.
