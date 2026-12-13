import asyncio

from ..config.constants import ATTEMPT_RECOVERY_BATCH_SIZE
from ..config.lifespan import open_resources
from ..datasources.postgresql.repositories.reserved_recovery import PostgreSQLReservedRecovery
from ..datasources.postgresql.repositories.submit_intents import PostgreSQLSubmitIntents


async def recover_once() -> None:
    async with open_resources() as resources:
        await PostgreSQLSubmitIntents(sessions=resources.sessions).quarantine_expired(
            limit=ATTEMPT_RECOVERY_BATCH_SIZE,
        )
        await PostgreSQLReservedRecovery(sessions=resources.sessions).recover_expired(
            limit=ATTEMPT_RECOVERY_BATCH_SIZE,
        )


def main() -> None:
    asyncio.run(recover_once())
