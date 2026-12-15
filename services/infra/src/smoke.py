import asyncio
from collections.abc import Awaitable, Callable
from os import environ
from uuid import uuid4

from ai_clickhouse.connection import ClickHouseConnection
from ai_config.options import (
    ClickHouseOptions,
    PostgreSQLOptions,
    RabbitMQOptions,
    RedisOptions,
    S3Options,
)
from ai_rabbitmq.connection import RabbitMQConnection
from ai_rabbitmq.publisher import RabbitMQPublisher
from ai_redis.connection import RedisConnection
from ai_storage.connection import S3Connection
from pydantic import HttpUrl, SecretStr

from libs.datasources.postgresql.connection import PostgreSQLConnection, ping

from .queries import CLICKHOUSE_HEALTH_CHECK


async def postgres() -> None:
    async with PostgreSQLConnection(
        options=PostgreSQLOptions(
            host=environ["POSTGRES_HOST"],
            database=environ["POSTGRES_DB"],
            username=environ["POSTGRES_CORE_USER"],
            password=SecretStr(environ["POSTGRES_CORE_PASSWORD"]),
        )
    ).open() as engine:
        await ping(engine)


async def redis(prefix: str) -> None:
    async with RedisConnection(
        options=RedisOptions(
            host=environ[f"{prefix}_HOST"],
            password=SecretStr(environ[f"{prefix}_PASSWORD"]),
        )
    ).open() as client:
        if not await client.ping():
            raise RuntimeError("Redis ping failed")
        key = f"smoke:{uuid4().hex}"
        try:
            await client.set(key, b"smoke", ex=60)
            if await client.get(key) != b"smoke":
                raise RuntimeError("Redis roundtrip failed")
        finally:
            await client.delete(key)


async def rabbitmq() -> None:
    async with RabbitMQConnection(
        options=RabbitMQOptions(
            host=environ["RABBITMQ_HOST"],
            username=environ["RABBITMQ_USER"],
            password=SecretStr(environ["RABBITMQ_PASSWORD"]),
        )
    ).open() as connection:
        async with connection.channel(publisher_confirms=True, on_return_raises=True) as channel:
            queue = await channel.declare_queue(exclusive=True, auto_delete=True)
            message_id = uuid4()
            publisher = RabbitMQPublisher(exchange=channel.default_exchange)
            await publisher.publish(message_id=message_id, routing_key=queue.name, body=b"{}")
            message = await queue.get(timeout=5, fail=True)
            if message is None:
                raise RuntimeError("Missing smoke message")
            async with message.process(requeue=False):
                if message.message_id != str(message_id) or message.body != b"{}":
                    raise RuntimeError("RabbitMQ roundtrip failed")


async def clickhouse() -> None:
    async with ClickHouseConnection(
        options=ClickHouseOptions(
            host=environ["CLICKHOUSE_HOST"],
            database="analytics",
            username=environ["CLICKHOUSE_USER"],
            password=SecretStr(environ["CLICKHOUSE_PASSWORD"]),
        )
    ).open() as client:
        result = await client.query(CLICKHOUSE_HEALTH_CHECK)
        if result.result_rows[0][0] != 1:
            raise RuntimeError("ClickHouse probe failed")


async def storage() -> None:
    async with S3Connection(
        options=S3Options(
            endpoint_url=HttpUrl(environ["S3_ENDPOINT"]),
            access_key=SecretStr(environ["S3_ACCESS_KEY"]),
            secret_key=SecretStr(environ["S3_SECRET_KEY"]),
        )
    ).open() as client:
        # Disposable private bucket on local development storage only.
        bucket = f"smoke-{uuid4().hex}"

        def roundtrip() -> None:
            client.create_bucket(Bucket=bucket)
            try:
                client.put_object(Bucket=bucket, Key="probe", Body=b"smoke")
                body = client.get_object(Bucket=bucket, Key="probe")["Body"]
                try:
                    if body.read() != b"smoke":
                        raise RuntimeError("S3 roundtrip failed")
                finally:
                    body.close()
            finally:
                client.delete_object(Bucket=bucket, Key="probe")
                client.delete_bucket(Bucket=bucket)

        await asyncio.to_thread(roundtrip)


async def run() -> None:
    checks: dict[str, Callable[[], Awaitable[None]]] = {
        "postgres": postgres,
        "redis-auth": lambda: redis("REDIS_AUTH"),
        "redis-runtime": lambda: redis("REDIS_RUNTIME"),
        "rabbitmq": rabbitmq,
        "clickhouse": clickhouse,
        "s3": storage,
    }
    failed = False
    for name, check in checks.items():
        try:
            async with asyncio.timeout(60):
                await check()
            print(f"{name}: OK")
        except Exception:
            # Don't expose infrastructure DSNs or raw driver exception bodies.
            print(f"{name}: FAILED")
            failed = True
    if failed:
        raise SystemExit(1)


def main() -> None:
    asyncio.run(run())
