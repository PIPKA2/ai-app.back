import asyncio

from libs.datasources.postgresql.connection import PostgreSQLConnection
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ..config.resources import PostgreSQLCoreConfig
from ..datasources.postgresql.uow import SettlementUnitOfWorkFactory
from ..services.settlement import SettlementService


async def settle_once() -> int:
    config = PostgreSQLCoreConfig.from_env()
    async with PostgreSQLConnection(options=config.postgres).open() as engine:
        uow = SettlementUnitOfWorkFactory(sessions=PostgreSQLSessionFactory(engine=engine))
        return await SettlementService(uow=uow).run_once()


def main() -> None:
    try:
        count = asyncio.run(settle_once())
    except Exception:
        raise SystemExit('Settlement stopped; failed transaction rolled back') from None
    print(f'completed={count}')
