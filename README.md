# AI App Backend

Python 3.12, uv workspace, DDD modular monolith and independent provider microservices.

Stage 02 source snapshot is prepared locally. This initial commit is only a publication bootstrap, not the complete backend.

PostgreSQL owns users, provider accounts, subscriptions, billing and generation metadata; Redis Auth owns access/refresh sessions; ClickHouse stores generation and worker events; private S3-compatible storage owns media bytes.
