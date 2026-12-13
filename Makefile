.PHONY: sync test lint gateway control mock-upstream
sync:
	uv sync --locked --all-packages
test:
	uv run --locked pytest
lint:
	uv run --locked ruff check .
	uv run --locked mypy services libs
gateway:
	uv run --package platform-core ai-gateway
control:
	uv run --package platform-core uvicorn platform_core.bootstrap.apps:create_control --factory --port 8001
mock-upstream:
	uv run --package ai-mock-upstream uvicorn mock_upstream.main:create_app --factory --port 8002
