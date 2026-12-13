from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError


# One bounded CPU pool budget per process, not per request. Parameters are provisional
# until memory/latency load tests on production hardware.
_LIMITER = CapacityLimiter(4)
_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)
# Fixed dummy verifier (not a credential) for nonexistent/passwordless accounts.
_DUMMY = "$argon2id$v=19$m=65536,t=3,p=2$8jfz9/eGGOpT5dFW17LOuw$2LCkR/uk+MnYiKJA58I3/dIOSltEr6rnG6Ph2hOXN08"


class PasswordService:
    async def hash(self, password: str) -> str:
        return await to_thread.run_sync(_HASHER.hash, password, limiter=_LIMITER)

    async def verify(self, password: str, encoded: str | None) -> bool:
        def check() -> bool:
            try:
                matched = _HASHER.verify(encoded or _DUMMY, password)
            except (VerificationError, InvalidHashError):
                return False
            return bool(encoded and matched)
        return await to_thread.run_sync(check, limiter=_LIMITER)
