from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

from ..config.constants import (
    ARGON2_MEMORY_COST,
    ARGON2_PARALLELISM,
    ARGON2_TIME_COST,
    DUMMY_PASSWORD_HASH,
    PASSWORD_HASH_CONCURRENCY,
)


class PasswordService:
    def __init__(
        self,
        *,
        hasher: PasswordHasher,
        limiter: CapacityLimiter,
    ) -> None:
        self._hasher = hasher
        self._limiter = limiter

    async def hash(self, password: str) -> str:
        return await to_thread.run_sync(self._hasher.hash, password, limiter=self._limiter)

    async def verify(self, password: str, encoded: str | None) -> bool:
        def check() -> bool:
            try:
                matched = self._hasher.verify(encoded or DUMMY_PASSWORD_HASH, password)
            except (VerificationError, InvalidHashError):
                return False
            return bool(encoded and matched)

        return await to_thread.run_sync(check, limiter=self._limiter)


def create_password_service() -> PasswordService:
    return PasswordService(
        hasher=PasswordHasher(
            time_cost=ARGON2_TIME_COST,
            memory_cost=ARGON2_MEMORY_COST,
            parallelism=ARGON2_PARALLELISM,
            type=Type.ID,
        ),
        limiter=CapacityLimiter(PASSWORD_HASH_CONCURRENCY),
    )
