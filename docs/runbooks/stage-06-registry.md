# Stage 06 — Registry foundation (part 1)

This increment is an internal application service, not an exposed Control API.
Do not invoke it with identity values taken from an untrusted request. The service
session exchange/refresh, broker ACL provisioning and authenticated HTTP routes
are the next acceptance gate. No real provider is enabled by this change.

## Data ownership

- PostgreSQL `catalog.provider_manifests`: immutable discovered manifest versions,
  SHA-256 canonical digest, service identity and discovery time. Registration checks
  the provisioned service/provider binding in the same transaction; locks the provider
  and rejects a lower version or changed content at the same version. Discovery is
  independent from admin-approved canonical model mapping, price rules and route
  activation. No automatic approval or price change occurs.
- Redis Runtime `registry:v1:instances:{provider}:{instance_id}`: live lease with
  30-second TTL. Recommended heartbeat interval: 10 seconds. Lua compares service
  identity, rejects incompatible re-registration, does not recreate a missing lease
  on heartbeat, and makes draining irreversible for a live lease. Use a fresh UUID
  per worker process. A missing lease requires a new registration.
- No provider token, username, password, broker secret or media bytes in the registry.

## Availability

`ready()` is a candidate snapshot, not authorization to dispatch. It uses bounded
SCAN/MGET and requires the exact approved manifest digest. Incompatible or draining
instances and expired keys are excluded. On Redis error or scan budget exhaustion,
fail closed; never return a partial view as authoritative. Dispatcher must additionally
check current PostgreSQL provider, route, account and service enabled state before
reserving a task. Revocation can leave a stale Redis lease until TTL expires. The
heartbeat verifies identity in PG, but there is no cross-store transaction. These
constraints must be tested at dispatcher integration; do not treat Redis as truth.

Manifest input is bounded by serialized size, node count and depth. JSON Schema
Draft 2020-12 syntax is checked; references, regex and dialect changes are rejected.
An HTTP body size cap and authenticated per-service request quota are required before
exposing the registration route. Schema validation is not proof of external capability.

## Verification

```sh
uv run pytest tests/test_registry.py tests/test_persistence.py
TEST_REGISTRY_REDIS_URL=redis://<disposable-runtime>/0 uv run pytest tests/test_registry_redis_integration.py
```

The Redis integration test creates a random provider namespace and cleans up its key.
Never use a production Redis for this test. Live PostgreSQL concurrency tests,
service session exchange, authenticated registry routes, broker/consumer lifecycle,
admin manifest approval, worker heartbeat runner and hot-plug E2E are still open.
