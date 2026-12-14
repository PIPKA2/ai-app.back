# Control runtime v1 — Stage 12 part 10

Opt-in standalone Linux process: uv run ai-control-runtime.
It is separate from the FastAPI Control HTTP process and must not be started
once per HTTP worker. Existing operator-triggered commands remain available.

Configuration inherits OutboxConfig (PostgreSQL core and RabbitMQ credentials)
and requires REDIS_RUNTIME_HOST and REDIS_RUNTIME_PASSWORD. Optional positive
intervals in seconds: DISPATCH_INTERVAL=1, OUTBOX_INTERVAL=1,
RECOVERY_INTERVAL=5, SETTLEMENT_INTERVAL=1. Maximum interval is 3600.
No Redis Auth, S3 or provider credentials are needed by this process.

One shared PostgreSQL engine/session factory, Redis Runtime connection and
confirmed RabbitMQ publisher channel are opened per process. Four independent
TaskGroup jobs call existing batch services. Recovery quarantines expired
submit intents before reissuing expired reserved claims. Existing transaction,
lease, fence and outbox semantics are unchanged. No automatic external submit
retry is introduced. Outbox deferred/lost rows retain existing durable backoff.

SIGINT/SIGTERM stop new batches and interrupt idle waits; active batches finish
before resources close. There is no hard shutdown deadline in this increment;
the process manager must enforce a termination budget. Any uncaught job
exception stops the whole runtime and cancels siblings. Financial conflicts
are not silently retried in-process. Logs identify the failed job without
exception contents; inspect durable state and operational metrics before restart.
No Docker service, worker broker startup or automated restart policy is added.

Run uv run pytest -q tests/test_control_runtime.py for the isolated scheduler
tests. These were authored but not executed in the repository environment.
Live PostgreSQL, Redis and RabbitMQ acceptance, topology/ACLs, production
credential provider, metrics/alerting and end-to-end worker deployment remain
required before unattended production use.
