from secrets import token_bytes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr
from ....types.dataclasses.provider_sessions import ProviderSessionScope
from ....types.protocols.provider_sessions import RedisAuthClient
from ..scripts import INSTALL_PROVIDER_SESSION


class ProviderTokenCipher:
    """Runtime-injected AEAD key; production KMS/key rotation remains a deployment task."""

    def __init__(self, *, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("AES-256 key required")
        self._cipher = AESGCM(key)

    def encrypt(self, *, token: SecretStr, redis_key: str) -> bytes:
        nonce = token_bytes(12)
        return nonce + self._cipher.encrypt(
            nonce, token.get_secret_value().encode(), redis_key.encode(),
        )

    def decrypt(self, *, value: bytes, redis_key: str) -> SecretStr:
        return SecretStr(self._cipher.decrypt(value[:12], value[12:], redis_key.encode()).decode())


class ProviderSessionStore:
    """Redis Auth only. Caller must already be authorized by Credential Broker.

    Initial issued pairs only; no upstream login, refresh or reauthentication.
    Rotation needs separate renewable lease, fencing, version CAS and recovery.
    """

    def __init__(self, *, redis_auth: RedisAuthClient, cipher: ProviderTokenCipher) -> None:
        self._redis = redis_auth
        self._cipher = cipher

    async def install_initial(
        self,
        *,
        scope: ProviderSessionScope,
        access: SecretStr,
        refresh: SecretStr,
        access_ttl: int,
        refresh_ttl: int,
    ) -> bool:
        if min(access_ttl, refresh_ttl) <= 0:
            raise ValueError("Token expiry must be positive")
        if not access.get_secret_value() or not refresh.get_secret_value():
            raise ValueError("Empty token")
        access_key, refresh_key = f"{scope.prefix}:access", f"{scope.prefix}:refresh"
        result = await self._redis.eval(
            INSTALL_PROVIDER_SESSION, 3, access_key, refresh_key, f"{scope.prefix}:session",
            self._cipher.encrypt(token=access, redis_key=access_key),
            self._cipher.encrypt(token=refresh, redis_key=refresh_key),
            access_ttl, refresh_ttl,
        )
        return result == 1

    async def get_access(self, *, scope: ProviderSessionScope) -> SecretStr | None:
        key = f"{scope.prefix}:access"
        value = await self._redis.get(key)
        if value is None:
            return None
        return self._cipher.decrypt(value=value, redis_key=key)
