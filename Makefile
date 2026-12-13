.PHONY: sync test lint gateway control mock-upstream
sync:
	uv sync --locked --all-packages --no-editable
test:
	uv run --locked pytest
lint:
	uv run --locked ruff check .
	uv run --locked mypy -p ai_api -p mock_upstream -p ai_types -p ai_tools -p ai_errors -p ai_http -p ai_provider_sdk
gateway:
	uv run --package ai-api ai-gateway
control:
	uv run --package ai-api ai-control
mock-upstream:
	uv run --package ai-mock-upstream uvicorn mock_upstream.app:create_app --factory --port 8002
