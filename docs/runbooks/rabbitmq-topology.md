# RabbitMQ topology — Stage 12 part 13

Use the isolated local broker only. Create a dedicated existing untagged
publisher user and a different untagged worker user per provider through the
authorized operator workflow. The provisioner does not create users, change
passwords, create vhosts, delete queues or purge messages. The vhost must already
exist. Permissions are replaced for the two supplied users in that vhost; use
only dedicated identities and never reuse a worker user for another provider.

Inject RUNTIME_RABBITMQ_USER, PROVIDER_RABBITMQ_USER and RABBITMQ_PROVIDER
(default mock in Compose) into the existing local infrastructure environment.

    docker compose --env-file /dev/null --profile migration run --rm --build rabbitmq-provision

Standalone: uv run ai-rabbitmq-provision with RABBITMQ_MANAGEMENT_URL,
RABBITMQ_MANAGEMENT_USER, RABBITMQ_MANAGEMENT_PASSWORD, RABBITMQ_VHOST
(default /), RABBITMQ_PROVIDER, RUNTIME_RABBITMQ_USER and PROVIDER_RABBITMQ_USER.
Use HTTPS outside trusted local infrastructure. Do not expose management port.
The worker broker URL must use the corresponding worker user and vhost.

Durable command/direct, event/topic and dead/direct exchanges, provider quorum
queue with delivery limit 5 and at-least-once dead-lettering, quorum DLQ, shared
analytics quorum queue bound to generation.#. Analytics is a reserved provider
name. No analytics consumer is installed; monitor backlog. Publisher writes
only command/event exchanges. Worker reads its queue and the direct-reply
pseudo-queue; configure is limited to the latter. Actual FastStream permissions
must be verified on the pinned broker/version before unattended execution.

Declarations and exact bindings are additive; permission replacement is explicit.
Calls are not transactional and partial application is possible. Conflicts stop
the CLI without deleting resources. No automatic retry queue or DLQ replay:
reconcile durable database state before replay. Immediate NACK/requeue can
exhaust the delivery limit during outages.

Tests: uv run pytest -q tests/test_rabbitmq_topology.py.
Authored but not executed; no live broker or Docker acceptance.

References: https://www.rabbitmq.com/docs/4.0/http-api-reference
and https://www.rabbitmq.com/docs/access-control.
