# ADR 0004 — Infrastructure foundation and lifecycle

Status: proposed implementation; stage 01 acceptance remains open.

- Keep `services/api/src` and reference layout. Implement reusable database
  connections in `libs/datasources` and network clients in `libs/clients`.
- Gateway/control share the API distribution/image, but run as separate
  entrypoints. Each process creates a PostgreSQL engine, session factory and
  two separate Redis clients during lifespan. FastAPI routes obtain dependencies
  through typed Depends providers. `app.state` only owns lifecycle resources;
  business use cases decide transaction scope. No commit in a request dependency.
- Gateway/control readiness checks PostgreSQL and both Redis instances. Neither
  ClickHouse, RabbitMQ nor S3 is a synchronous readiness dependency of the API.
  Liveness does not contact infrastructure. Connections are lazy so a temporary
  network outage yields unready rather than blocking a process indefinitely.
- Local Compose uses a private data network and an external provider network.
  Only RabbitMQ and control attach to both. Public API binds loopback in dev.
- Bootstrap is runtime environment injection by an authorized launcher, no
  application credential files, no default passwords and no production workload
  identity claim. PostgreSQL initial roles are separate bootstrap admin,
  migration owner and application role. Grant schema/table privileges in stage
  02. RabbitMQ/ClickHouse/S3 use local bootstrap identities for smoke only;
  least privilege per process and provider provisioning remain future work.
- Redis Auth and Runtime use separate persistent instances with noeviction,
  AOF everysec (nonzero RPO) and different runtime bootstrap passwords. Generic
  owner-checked leases are not session rotation or external exactly-once.
- Smoke runner tests PG SELECT, Redis read/write, RabbitMQ confirmed publish
  and consume, CH SELECT, and a disposable private S3 bucket round trip.
  It is a dev-only process, not an independent business microservice.
- Image tags and dependency bounds are candidates, not verified production
  pins. Resolve and commit uv.lock on an online Python 3.12 environment.
  Production TLS, ACL/network policy, KMS/workload identity, backups and restore
  are not implemented by local Compose. No live infrastructure test has run.

References: Implementation Guide §§3.1–3.2; SPEC §§4, 5.3.1, 16.
