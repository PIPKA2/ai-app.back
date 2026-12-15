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


MOCK_COMPOSE = docker compose --env-file /dev/null -f docker-compose.yaml -f docker-compose.mock.yaml --profile pipeline

.PHONY: mock-config mock-pipeline-up mock-pipeline-logs
mock-config:
	$(MOCK_COMPOSE) config --quiet
mock-pipeline-up: mock-config
	$(MOCK_COMPOSE) up -d --build api control control-runtime mock-worker mock-health
mock-pipeline-logs:
	$(MOCK_COMPOSE) logs --tail 100 control-runtime mock-worker mock-health

.PHONY: e2e-mock
e2e-mock:
	uv run --locked --package ai-api python scripts/e2e_mock.py

.PHONY: mock-bootstrap
mock-bootstrap:
	uv run --locked --package ai-api python scripts/bootstrap_mock.py


.PHONY: prepare-lock mock-acceptance
prepare-lock:
	uv lock --python 3.12
mock-acceptance:
	@test -f uv.lock || (echo "Missing uv.lock; run make prepare-lock and review the result" >&2; exit 1)
	uv run --locked --package ai-api python scripts/mock_acceptance.py


ANALYTICS_COMPOSE = docker compose --env-file /dev/null -f docker-compose.yaml -f docker-compose.analytics.yaml --profile analytics

.PHONY: analytics-provision analytics-up analytics-logs
analytics-provision:
	$(ANALYTICS_COMPOSE) run --rm --build analytics-rabbit-provision
analytics-up: analytics-provision
	$(ANALYTICS_COMPOSE) up -d --build analytics-consumer
analytics-logs:
	$(ANALYTICS_COMPOSE) logs --tail 100 analytics-consumer
