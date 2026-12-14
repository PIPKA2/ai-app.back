# Provider refresh v1 — Stage 12 part 17 (foundation)

The existing encrypted Redis Auth session store now supports atomic refresh
take and fenced commit. Take deletes both old token keys before any upstream
call and leaves a persistent blocked session marker plus a 30-second owner
lease. Commit requires both matching marker and live owner. On cancellation,
timeout, invalid response or lost lease, the old refresh token is not replayed.
The blocked marker intentionally requires explicit reconciliation; automatic
re-login, cleanup and recovery are not implemented. Monitor persistent markers.
Redis persistence and failover must be validated; this is not an exactly-once
external guarantee. A lost successful commit reply may leave a usable new pair.

ProviderAuthenticationManager takes injected strategy mapping, session
repository and authorization protocol. It checks authorization around reads
and external refresh, uses a 20-second total budget and subtracts elapsed time
from returned TTLs. No concrete password/OAuth strategy, PostgreSQL authorizer,
initial-login flow, Redis cipher key deployment, or Control credential grant
integration is included. Auth-type and provider strategy binding must be
derived from trusted account metadata by the future caller, not user input.
Cross-store authorization and Redis commit are not atomic. Credential rotation
and disable must be rechecked at every grant; old scopes require cleanup.
Only the existing API-key generation path is deployed in source composition.

Run uv run pytest -q tests/test_provider_authentication.py.
Tests authored, not executed. Real Redis concurrency, expiry, persistence,
failover and stale-owner acceptance tests remain required.
