import argparse
import asyncio
from datetime import datetime

from ai_rabbitmq.connection import RabbitMQConnection

from libs.datasources.postgresql.connection import PostgreSQLConnection
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ..clients.outbox import ConfirmedOutboxPublisher
from ..config.analytics_replay import ReplayConfig
from ..datasources.postgresql.repositories.analytics_replay import AnalyticsReplayRepository
from ..services.analytics_replay import MAX_EVENTS, AnalyticsReplay
from ..types.dataclasses.analytics_replay import ReplayResult


async def run(
    *, start: datetime, end: datetime, limit: int, execute: bool, legacy_ledger: bool = False
) -> ReplayResult:
    config = ReplayConfig.from_env()
    async with PostgreSQLConnection(options=config.postgres).open() as engine:
        repository = AnalyticsReplayRepository(
            sessions=PostgreSQLSessionFactory(engine=engine), legacy_ledger=legacy_ledger
        )
        if not execute:
            return await AnalyticsReplay(repository=repository, publisher=None).run(
                start=start, end=end, limit=limit
            )
        async with RabbitMQConnection(options=config.rabbitmq).open() as connection:
            async with connection.channel(
                publisher_confirms=True, on_return_raises=True
            ) as channel:
                return await AnalyticsReplay(
                    repository=repository,
                    publisher=ConfirmedOutboxPublisher(channel=channel),
                ).run(start=start, end=end, limit=limit)


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay committed analytics facts")
    parser.add_argument("--start", required=True, type=datetime.fromisoformat)
    parser.add_argument("--end", required=True, type=datetime.fromisoformat)
    parser.add_argument("--limit", type=int, default=MAX_EVENTS)
    parser.add_argument("--source", choices=("published", "legacy-ledger"), default="published")
    parser.add_argument("--execute", action="store_true", help="Publish; default is dry-run")
    args = parser.parse_args()
    try:
        result = asyncio.run(
            run(
                start=args.start,
                end=args.end,
                limit=args.limit,
                execute=args.execute,
                legacy_ledger=args.source == "legacy-ledger",
            )
        )
    except Exception as error:
        raise SystemExit(
            f"Analytics replay stopped: {type(error).__name__}; safe to rerun the same interval"
        ) from None
    print(
        f"inspected={result.inspected} confirmed={result.confirmed} truncated={result.truncated}"
    )
    if result.truncated:
        raise SystemExit("Replay limit reached; split the interval and rerun")


if __name__ == "__main__":
    main()
