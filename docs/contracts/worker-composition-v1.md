# Worker composition v1 — Stage 12 part 11 (SDK)

create_worker(control=..., adapter=..., adapter_version=..., broker_url=...)
constructs one shared WorkerRuntime, SubmitExecutor, PollExecutor, MediaExecutor,
CommandConsumer and FastStream RabbitBroker. The adapter must implement
WorkerAdapter, including bounded media acquisition. The caller owns the HTTP
client contexts, process signals and stop event; it calls supervisor.run(stop=...).

Registration is initially not ready. Start the broker before advertising readiness.
A delivery during the startup window is NACKed by the existing consumer gate.
Provision finite delivery limits, DLQ and delayed retry before use; immediate
requeue may otherwise exhaust delivery limits. FastStream 0.7 start also
declares its direct-reply queue; verify required broker permissions against
the exact installed version. No claim is permitted before readiness.

On stop or lease loss cancel poll/media tasks, drain the live registry binding
when possible, stop the broker, then unregister. A partial broker startup
also attempts cleanup. Broker shutdown uses its configured graceful timeout;
already claimed tasks may be interrupted and must recover through durable
state. A failed broker stop still exits the registry context. No automatic
re-registration, submit replay or production enablement.

The supervisor does not yet monitor AMQP reconnect health continuously.
A connection failure after startup can leave registry readiness advertised
until other checks fail. Add transport health gating and validate actual
broker shutdown, ACLs, retry policies and startup delivery races before
production use. Control runtime recovery must run separately.

Unit scenarios added to tests/test_worker_supervisor.py cover start-before-ready,
drain-before-stop, partial startup cleanup and shutdown failure cleanup.
Not executed in the repository environment. Docker composition, concrete
provider CLI and full Mock infrastructure acceptance remain open.
