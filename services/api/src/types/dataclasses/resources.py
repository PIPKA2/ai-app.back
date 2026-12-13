from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING
from libs.datasources.postgresql.session import PostgreSQLSessionFactory
from ..protocols.readiness import Readiness
if TYPE_CHECKING:
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True, slots=True)
class Resources:
    postgres: "AsyncEngine"
    sessions: PostgreSQLSessionFactory
    redis_auth: "Redis"
    redis_runtime: "Redis"
    readiness: Readiness
