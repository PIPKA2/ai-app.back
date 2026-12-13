# ADR 0006 — Provider-local route JSON and shared contracts

Status: implemented for the draft PixVerse contract; registration/execution pending.

A provider owns its versioned `endpoints.json` (HTTP method and relative path),
packaged with its wheel. A local symbolic key enum is allowed for typed lookup,
but does not contain URIs. `ai_provider_sdk.endpoints.EndpointRegistry` validates
size, version, duplicate keys, exact key coverage, method and static path format,
and exposes immutable endpoint specs. Load once at provider startup via an explicit
factory; do not accept arbitrary route JSON from API callers or RabbitMQ messages.
The initial path validator supports literal segments only. Parameterized paths
require an explicitly reviewed, encoded path builder; do not use raw formatting.

`ai_types.dtos.v1.manifest.ProviderManifest` describes vendor model IDs, canonical
operation names, parameter schemas and capability flags. It is intentionally
separate from the transport route table. JSON manifests must not contain URIs,
credentials, request headers or secret values. The static manifest is not a
registration request: authenticated identity, readiness, model schema safety
validation, admin approval and prices remain core responsibilities. The model is
only a structural contract; recursive bounded JSON Schema validation and safe
registration are still required before accepting untrusted manifests.

Canonical operation names are extensible lower-case kebab-case strings shared
with command DTOs; core approves only operations it actually supports. Provider
adapter methods implement auth, payload/response mapping, rate limits, submit and
poll; JSON cannot encode arbitrary code, retries, auth, or business logic. A new
compatible provider ships its own wheel/config; no core URI edits or restart.

PixVerse's supplied 14 private paths are preserved exactly, with methods from the
old client. These are unverified operator-supplied routes, not evidence of access
or supported behavior. No live calls or automatic registration are enabled; the
manifest has zero models until authorization and schemas are confirmed.
