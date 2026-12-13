from dataclasses import dataclass
from os import environ

from ai_postgresql.connection import PostgreSQLOptions
from ai_redis.connection import RedisOptions


def required(name: str) -> str:
    value = environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required setting: {name}")
    return value


@dataclass(frozen=True, slots=True)
class ResourceConfig:
    postgres: PostgreSQLOptions
    redis_auth: RedisOptions
    redis_runtime: RedisOptions

    @classmethod
    def from_env(cls) -> "ResourceConfig":
        auth = RedisOptions(host=required("REDIS_AUTH_HOST"),
                            password=required("REDIS_AUTH_PASSWORD"))
        runtime = RedisOptions(host=required("REDIS_RUNTIME_HOST"),
                               password=required("REDIS_RUNTIME_PASSWORD"))
        if auth.host == runtime.host:
            raise RuntimeError("Redis Auth and Runtime require separate instances")
        return cls(
            postgres=PostgreSQLOptions(
                host=required("POSTGRES_HOST"), database=required("POSTGRES_DB"),
                username=required("POSTGRES_CORE_USER"), password=required("POSTGRES_CORE_PASSWORD"),
            ),
            redis_auth=auth, redis_runtime=runtime,
        )
