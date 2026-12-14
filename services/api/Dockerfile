FROM ghcr.io/astral-sh/uv:0.10.0 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . .
RUN uv sync --locked --package ai-api --no-dev --no-editable \
    && useradd --system --uid 10001 app
USER 10001
CMD ["/app/.venv/bin/ai-gateway"]
