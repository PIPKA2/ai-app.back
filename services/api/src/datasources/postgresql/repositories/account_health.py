from uuid import uuid4

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....types.dataclasses.account_health import HealthCandidate, HealthObservation
from ....types.dataclasses.credentials import CredentialScope, EncryptedCredential
from .. import queries


class PostgreSQLAccountHealth:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def due(self, *, limit: int) -> tuple[HealthCandidate, ...]:
        async with self._sessions.session() as session:
            rows = (
                (
                    await session.execute(
                        queries.MOCK_HEALTH_CANDIDATES,
                        {"limit": limit},
                    )
                )
                .mappings()
                .all()
            )
            return tuple(
                HealthCandidate(
                    credential=EncryptedCredential(
                        scope=CredentialScope(
                            id=row["id"],
                            account_id=row["account_id"],
                            purpose=row["purpose"],
                            auth_type=row["auth_type"],
                            version=row["version"],
                        ),
                        ciphertext=row["ciphertext"],
                        nonce=row["nonce"],
                        wrapped_dek=row["wrapped_dek"],
                        kek_id=row["kek_id"],
                    ),
                    updated_at=row["updated_at"],
                )
                for row in rows
            )

    async def record(self, *, candidate: HealthCandidate, observation: HealthObservation) -> bool:
        scope = candidate.credential.scope
        async with self._sessions.transaction() as session:
            result = await session.execute(
                queries.MOCK_HEALTH_RECORD,
                {
                    "event_id": uuid4(),
                    "account_id": scope.account_id,
                    "credential_id": scope.id,
                    "updated_at": candidate.updated_at,
                    "available": observation.available,
                    "balance": observation.balance,
                    "unit": observation.unit,
                    "cooldown": observation.cooldown_seconds,
                },
            )
            return result.scalar_one_or_none() is not None
