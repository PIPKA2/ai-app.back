# Worker supervisor v1 — Stage 12 part 8 (partial)

The SDK exposes WorkerSupervisor in ai_provider_sdk.supervisor. It owns one
WorkerRuntime incarnation and enables readiness after registration. It starts one
poll loop and one media acquisition/staging loop, each sequential internally,
with positive finite intervals (default 1 s, 5 s after normalized transient
errors). Existing executor deadlines and Control-side fences remain authoritative.

The supervisor stops on a supplied asyncio.Event, a lost registry lease or an
unexpected loop exception. It cancels in-flight operations before requesting
drain when the runtime is still ready. This is cancellation-based shutdown, not
a promise to finish all in-flight uploads. Durable claims and receipts remain
the recovery boundary. No upstream submit is performed and no direct replay of
a failed upload is attempted. A new iteration acquires a claim through Control.
The runtime is not automatically restarted.

Construct the runtime, PollExecutor and MediaExecutor with the same Control
client and worker binding, and call supervisor.run(stop=event). Do not open the
runtime separately. No CLI, broker subscriber, deployment startup or production
enablement is added. Dispatch, outbox, recovery and settlement still require
separate operator-triggered processes. The caller must provision dependencies,
credentials, safe decoder isolation and storage orphan reconciliation.

Unit test scenarios are in tests/test_worker_supervisor.py. Run:
    uv run pytest -q tests/test_worker_supervisor.py tests/test_worker_runtime.py

Tests were authored but not executed in the repository environment for this
increment; live PostgreSQL, Redis, RabbitMQ and S3 acceptance remains open.
