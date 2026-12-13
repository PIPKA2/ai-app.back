# ADR-0001: Hybrid DDD monorepo

Status: accepted architecture direction from user; package names and exact boundaries proposed.

Use uv workspace. Core owns PG business state and transaction boundaries. Independently
packaged provider workers and analytics use versioned contracts, not core repositories.
Common infrastructure lives in libs. Domain is framework independent. API dependencies
use Annotated and Depends; lifespan owns resources. No app.state service locator.
No physical split of billing and generations before a separate consistency ADR.
