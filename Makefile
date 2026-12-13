.PHONY: sync test lint gateway control mock-upstream
sync:
	uv sync --locked --all-packages --no-editable
test:
	uv run --locked pytest
lint:
	uv run --locked ruff check .
	uv run --locked mypy -p ai_config -p ai_api -p mock_upstream -p ai_types -p ai_tools -p ai_errors -p ai_http -p ai_provider_sdk -p libs.datasources.postgresql -p ai_redis -p ai_clickhouse -p ai_rabbitmq -p ai_storage -p ai_infra
gateway:
	uv run --package ai-api ai-gateway
control:
	uv run --package ai-api ai-control
mock-upstream:
	uv run --package ai-mock-upstream uvicorn mock_upstream.app:create_app --factory --port 8002

.PHONY: infra-up infra-smoke infra-down api-up
infra-up:
	./scripts/infra-up.sh
api-up:
	docker compose --env-file /dev/null up -d --build api control
infra-smoke:
	docker compose --env-file /dev/null --profile test run --rm --build smoke
infra-down:
	docker compose --env-file /dev/null down

.PHONY: migrate migration-sql
migrate:
	docker compose --env-file /dev/null --profile migration run --rm --build migrate
migration-sql:
	uv run --locked --package ai-api alembic -c services/api/alembic.ini upgrade head --sql

.PHONY: storage-init
storage-init:
	docker compose --env-file /dev/null --profile migration run --rm --build storage-init

.PHONY: clickhouse-migrate
clickhouse-migrate:
	docker compose --env-file /dev/null --profile migration run --rm --build clickhouse-migrate
