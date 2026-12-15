"""Read-only operator snapshot; never part of Gateway readiness."""

import asyncio
import json
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from typing import Self
from urllib.parse import quote, urlsplit

import httpx
from ai_clickhouse.connection import ClickHouseConnection
from ai_config.base import BSettings
from ai_config.options import ClickHouseOptions, PostgreSQLOptions
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import text

from libs.datasources.postgresql.connection import PostgreSQLConnection

from .analytics_provision import QUARANTINE
from .analytics_queries import INGESTION_OBSERVATIONS, OUTBOX_BACKLOG
from .rabbitmq_topology import ANALYTICS

TIMEOUT = 15
WINDOW = timedelta(days=1)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
FAMILIES = frozenset({"generation", "ledger", "provider-cost", "provider-health"})


class OutboxBacklog(BaseModel):
    model_config = ConfigDict(strict=True)
    pending: int = Field(ge=0)
    ready: int = Field(ge=0)
    leased: int = Field(ge=0)
    oldest_at: AwareDatetime | None


class QueueBacklog(BaseModel):
    model_config = ConfigDict(strict=True)
    messages_ready: int = Field(ge=0)
    messages_unacknowledged: int = Field(ge=0)


class Observation(BaseModel):
    model_config = ConfigDict(strict=True)
    family: str
    latest_event_us: int | None
    latest_insert_us: int | None
    max_delay_ms: int | None

    def snapshot(self, now: datetime) -> dict[str, object]:
        event_at = (
            EPOCH + timedelta(microseconds=self.latest_event_us)
            if self.latest_event_us is not None else None
        )
        insert_at = (
            EPOCH + timedelta(microseconds=self.latest_insert_us)
            if self.latest_insert_us is not None else None
        )
        return {
            "family": self.family,
            "latest_event_at": event_at.isoformat() if event_at else None,
            "latest_insert_at": insert_at.isoformat() if insert_at else None,
            "observed_event_age_seconds": (now - event_at).total_seconds() if event_at else None,
            "max_observed_delay_ms": self.max_delay_ms,
        }


class MetricsConfig(BSettings):
    metrics_postgres: PostgreSQLOptions
    metrics_clickhouse: ClickHouseOptions
    metrics_rabbitmq_origin: str
    metrics_rabbitmq_user: str = Field(min_length=1)
    metrics_rabbitmq_password: SecretStr = Field(min_length=1)
    metrics_rabbitmq_vhost: str = "/"

    @classmethod
    def from_env(cls) -> Self:
        return cls()  # type: ignore[call-arg]  # Required fields come from environment.


def management_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("Invalid management origin")
    return value


async def outbox_snapshot(postgres: PostgreSQLConnection) -> dict[str, object]:
    async with postgres.open() as engine:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text("SET LOCAL statement_timeout = '5s'"))
            row = (await conn.execute(text(OUTBOX_BACKLOG))).mappings().one()
            backlog = OutboxBacklog.model_validate(dict(row))
            return backlog.model_dump(mode="json")


async def queue_snapshot(client: httpx.AsyncClient, *, vhost: str) -> dict[str, object]:
    result: dict[str, object] = {}
    for name in (ANALYTICS, QUARANTINE):
        response = await client.get(f"/api/queues/{quote(vhost, safe='')}/{quote(name, safe='')}")
        response.raise_for_status()
        data = QueueBacklog.model_validate(response.json())
        result[name] = data.model_dump()
    return result


async def ingestion_snapshot(
    clickhouse: ClickHouseConnection, *, now: datetime
) -> list[dict[str, object]]:
    async with clickhouse.open() as client:
        result = await client.query(
            INGESTION_OBSERVATIONS,
            parameters={"start": now - WINDOW, "end": now},
            settings={"max_execution_time": 5, "max_memory_usage": 268435456, "readonly": 1},
        )
        rows = [
            Observation.model_validate(dict(zip(result.column_names, row, strict=True)))
            for row in result.result_rows
        ]
    if len(rows) != len(FAMILIES) or {row.family for row in rows} != FAMILIES:
        raise ValueError("Incomplete ingestion observations")
    return [row.snapshot(now) for row in rows]


async def probe(awaitable: Awaitable[object]) -> dict[str, object]:
    try:
        async with asyncio.timeout(TIMEOUT):
            return {"ok": True, "data": await awaitable}
    except Exception:
        # Never serialize a driver exception, request URL, password or payload.
        return {"ok": False, "data": None}


async def snapshot(
    *, postgres: PostgreSQLConnection, clickhouse: ClickHouseConnection,
    broker: httpx.AsyncClient, vhost: str,
) -> dict[str, object]:
    now = datetime.now(UTC)
    outbox, queues, ingestion = await asyncio.gather(
        probe(outbox_snapshot(postgres)),
        probe(queue_snapshot(broker, vhost=vhost)),
        probe(ingestion_snapshot(clickhouse, now=now)),
    )
    return {
        "sampled_at": now.isoformat(),
        "observation_window_seconds": int(WINDOW.total_seconds()),
        "ok": all(item["ok"] is True for item in (outbox, queues, ingestion)),
        "outbox": outbox,
        "queues": queues,
        "ingestion": ingestion,
    }


async def run(config: MetricsConfig) -> dict[str, object]:
    if config.metrics_clickhouse.database != "analytics":
        raise ValueError("Invalid metrics database")
    async with httpx.AsyncClient(
        base_url=management_origin(config.metrics_rabbitmq_origin),
        auth=(config.metrics_rabbitmq_user, config.metrics_rabbitmq_password.get_secret_value()),
        timeout=5,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        return await snapshot(
            postgres=PostgreSQLConnection(options=config.metrics_postgres),
            clickhouse=ClickHouseConnection(options=config.metrics_clickhouse),
            broker=client,
            vhost=config.metrics_rabbitmq_vhost,
        )


def main() -> None:
    try:
        result = asyncio.run(run(MetricsConfig.from_env()))
    except Exception:
        raise SystemExit("Analytics metrics configuration unavailable") from None
    print(json.dumps(result))
    if not result["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
