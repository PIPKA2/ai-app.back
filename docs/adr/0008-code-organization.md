# ADR 0008 — Explicit dependency graph and compact service code organization

Status: accepted by operator's instructions, implementation in progress.

- Keep uv workspace and independent provider services. Shared technical types
  and protocols live in `libs/types`; service-specific types stay local.
- `services/api/src/datasources/models` owns SQLAlchemy models;
  `datasources/repositories` owns database/Redis persistence adapters. The shared
  `libs/datasources` packages do not own service-specific tables or queries.
- Dataclass definitions are under `types/dataclasses`, structural interfaces
  under `types/protocols`. Domain values retain their invariant checks and
  behavior; relocating declarations is not permission to share domain models.
- Domain-specific exceptions live in the owning service's `errors/` package. `constants/errors.py` maps
  exception classes to immutable HTTP error specifications; the handler resolves
  class inheritance and never serializes raw errors. Request ID middleware
  uses `request.state`; no resource lookups via `app.state` or `request.state`.
- `constants/auth.py` owns immutable security defaults. Argon2 hasher and its
  capacity limiter are runtime objects created once per API application lifespan.
  They are injected into `PasswordService`, which is injected into
  `IdentityService`. `ResourceScope` binds dependencies in the application
  factory (FastAPI dependency overrides), with no process-global registry.
  Tests can replace providers without creating real infrastructure.
- Business services and UoW take constructor arguments; endpoints use named
  `Annotated[..., Depends(...)]` aliases. Router code does not execute SQL.
- API key management requires a user session; scoped API keys cannot perform
  administrative actions. Admin adjustments and financial mutations are future
  transactional billing work, not part of this change.

Verification: architecture tests assert declaration paths and no state access
outside request-context handlers/middleware. Full runtime acceptance remains
open until the target workspace dependencies and infrastructure are available.

- Service-specific enums live in `src/types/enums`, immutable sets in `src/constants`, exceptions in `src/errors`; `__init__.py` files contain no implementations. Health follows the same router/DTO/dependency layout as auth and billing.
- Provider account login, password, permanent API key and OAuth client secrets are encrypted together in `security.provider_credentials` using a random per-record AES-256-GCM DEK wrapped by an injected KEK provider. AAD binds record, account, purpose, auth type and credential version. No raw access/refresh tokens belong in the envelope: those are Redis Auth only. User passwords remain one-way Argon2id; user-issued API keys and opaque session tokens remain digest-only. Production KMS, authorized credential broker and credential lifecycle/rotation are not wired yet; no plaintext fallback. Never put secrets in provider metadata, URLs, event payloads or logs. Use TLS and encrypted infrastructure volumes/backups in production. Login email for platform identity remains an indexed identifier; encrypting searchable PII needs a separate threat model and blind-index design.
