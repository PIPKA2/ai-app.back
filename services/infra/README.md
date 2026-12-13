# Infrastructure processes

Stage 01: `ai-infra-smoke` is a one-shot development check, not a business
worker. PostgreSQL initialization and Redis startup scripts contain no secrets.
Dispatcher, scheduler, outbox relay, state consumer and media worker are not
implemented yet. They will reuse the API's transaction/application code where
necessary; external provider services never import that code or access core DBs.

See `docs/runbooks/local-infrastructure.md`.
