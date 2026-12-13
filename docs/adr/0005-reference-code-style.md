# ADR 0005 — Reference code conventions and persistence foundation

Status: adopted for this implementation; integration acceptance pending.

Use `example-code.zip` conventions: `BSettings`, frozen `BOptions`, nested
HTTP timeout and limits, `HTTPConnection.client` cached property,
`BaseHTTPClient` in `base.py`, shared interfaces/protocols and explicit exports.
Keep existing workspace package names, versioned DTOs and generation-specific
contracts. Do not copy unrelated checker status enums or commands. Fix the
reference's HTTP exception-name collision, invalid Enum inheritance, event
validation mismatch and module-level property. `HTTPConnection` owns one
client per lifecycle; do not reuse a closed connection or retry ambiguous
submissions automatically. Configuration reads runtime env only, not .env.
`SecretStr` is masking, not encryption. Secret-bearing exception chains remain
suppressed in public transport errors.

PostgreSQL options retain split host/user/password fields rather than raw DSN
for compatibility with existing Compose and trusted launcher. Other options
are centralized in `libs/config/options/`. Shared DeclarativeBase lives in
`libs/datasources/postgresql/base.py`; actual tables belong to the API service.
Repositories map to domain objects, accept one caller-owned AsyncSession and
never commit. UoW opens the transaction before yielding repositories and exits
before a successful API response. No business writes are exposed yet.

Initial migration revisions 0001/0002 cover only identity and wallets.
Additional CHECK constraints for nonnegative limits and wallet version are
implementation refinements to the original SQL sketches. Audit table has
SELECT/INSERT only. Core table privileges are not per-user authorization;
application ownership checks are still required in later stages.
