# ADR-0002 — Compact service layout

Status: accepted for repository organization (user's reference screenshot).

Supersedes only directory/package layout in architecture v1.3 and ADR-0001.
Transactional guarantees, data ownership, provider contracts and staged implementation remain unchanged.

- `services/api/src` is the transactional application: routes, handlers,
  middleware, config, cli, domain; application use cases and repositories are
  added when needed. Public and internal HTTP roles are separate processes.
- `services/providers/<name>` contains independently built provider services.
  The existing mock-upstream is a test-only server, not a provider worker.
- `services/infra` holds future background roles. Core transactional roles may
  use API/core use cases through a composition root and share one PG transaction;
  independent analytics must consume contracts without importing core internals.
- `libs/<name>` contains actual reusable code without `src/<name>` nesting.
  Explicit setuptools package mapping preserves unique import namespaces.
- `uv workspace` and independent package manifests remain mandatory.
- FastAPI route dependencies use Depends and Annotated; request.state is used
  only by middleware/exception handlers for request IDs, not service resolution.
- No empty layers or fake implementations. Introduce folders as functionality grows.

No new runtime data ownership, remote API behavior, or SQL contracts are introduced.
