# Worker runtime v1

The provider SDK owns a `ControlClient` and a single-incarnation `WorkerRuntime`.
The Control client uses the existing `/internal/v1/auth/exchange`, `/auth/refresh`
and `/internal/v1/registry/{register,heartbeat,unregister}` contracts. It is not the
upstream provider HTTP client. Use a dedicated connection, TLS to Control in
production, no redirects, no ambient proxy configuration and no body/header logging.

```python
async with control_connection.open() as client:
    control = ControlClient(
        http=BaseHTTPClient(client=client),
        service_id=service_id,
        bootstrap_secret=bootstrap_secret,
    )
    worker = WorkerRuntime(
        control=control,
        manifest=adapter.manifest(),
        adapter_version=adapter_version,
    )
    async with worker.open():
        # Initialize the future consumer, then advertise readiness.
        await worker.set_ready(True)
        # The consumer must check worker.require_ready() before new claims.
        # A supervisor also waits for worker.wait_lost() and stops admission.
        await worker.begin_drain()
        # Stop delivery and drain already claimed tasks before leaving the scope.
```

The example is wiring guidance, not a deployed RabbitMQ consumer. Registration
starts not ready; the caller explicitly enables admission. A worker sends a
heartbeat every 10 seconds. The local admission deadline uses request start plus
30-second TTL minus a 5-second safety margin. The HTTP call is bounded by five
seconds; access token rotation is serialized. The client discards the old token
pair before sending refresh, so an ambiguous reply never triggers a replay.
A failed heartbeat, mismatched owner/version/manifest or expired local lease
closes admission. A lost lease is not automatically registered again; restart
with a new runtime/instance ID. Explicit drain is irreversible for an instance.
Unregister on context exit is best effort; the server-side TTL remains the fallback.
A failed local heartbeat does not itself revoke the Redis record immediately.
The dispatcher/claim handler must independently validate current authorization,
lease and fence; local readiness alone is not a claim or a credential grant.

Tests exercise the real client via HTTPX MockTransport (not a deployed Control
server), including loss of a refresh response, token rotation, background heartbeat,
lease expiry and draining. Live Redis, Control deployment and RabbitMQ integration
are still required for acceptance.
