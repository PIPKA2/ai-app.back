import json
from collections.abc import Mapping
from secrets import token_bytes
from types import MappingProxyType

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

from ..config.constants import (
    AES_KEY_BYTES,
    CREDENTIAL_FIELDS,
    CREDENTIAL_SCHEMA_VERSION,
    GCM_NONCE_BYTES,
    MAX_CREDENTIAL_BYTES,
)
from ..errors.security import CredentialIntegrityError
from ..types.dataclasses.credentials import (
    CredentialScope,
    EncryptedCredential,
    ProviderSecrets,
)
from ..types.protocols.credentials import KeyEncryptionProvider


def credential_context(scope: CredentialScope) -> bytes:
    return json.dumps(
        [
            CREDENTIAL_SCHEMA_VERSION,
            str(scope.id),
            str(scope.account_id),
            scope.purpose,
            scope.auth_type,
            scope.version,
        ],
        separators=(",", ":"),
    ).encode()


class LocalKeyEncryptionProvider:
    """Injected development KEK; production must use an external KMS adapter."""

    def __init__(self, *, key_id: str, key: bytes) -> None:
        if len(key) != AES_KEY_BYTES or not key_id:
            raise ValueError("Invalid KEK configuration")
        self._key_id = key_id
        self._cipher = AESGCM(key)

    @property
    def key_id(self) -> str:
        return self._key_id

    async def wrap(self, *, key: bytes, context: bytes) -> bytes:
        nonce = token_bytes(GCM_NONCE_BYTES)
        return nonce + self._cipher.encrypt(nonce, key, b"credential-dek:" + context)

    async def unwrap(self, *, wrapped: bytes, key_id: str, context: bytes) -> bytes:
        if key_id != self.key_id:
            raise CredentialIntegrityError("Credential key unavailable")
        try:
            return self._cipher.decrypt(
                wrapped[:GCM_NONCE_BYTES],
                wrapped[GCM_NONCE_BYTES:],
                b"credential-dek:" + context,
            )
        except (ValueError, InvalidTag):
            raise CredentialIntegrityError("Credential integrity check failed") from None


class LocalKeyRingProvider:
    """Immutable development key ring; new wraps use only the active key."""

    def __init__(self, *, active_key_id: str, keys: Mapping[str, bytes]) -> None:
        if active_key_id not in keys or not 1 <= len(keys) <= 16:
            raise ValueError("Invalid development key ring")
        if len(set(keys.values())) != len(keys):
            raise ValueError("Distinct key versions require distinct key material")
        self._keys = MappingProxyType(
            {
                key_id: LocalKeyEncryptionProvider(key_id=key_id, key=key)
                for key_id, key in keys.items()
            }
        )
        self._active_key_id = active_key_id

    @property
    def key_id(self) -> str:
        return self._active_key_id

    async def wrap(self, *, key: bytes, context: bytes) -> bytes:
        return await self._keys[self.key_id].wrap(key=key, context=context)

    async def unwrap(self, *, wrapped: bytes, key_id: str, context: bytes) -> bytes:
        provider = self._keys.get(key_id)
        if provider is None:
            raise CredentialIntegrityError("Credential key unavailable")
        return await provider.unwrap(wrapped=wrapped, key_id=key_id, context=context)


class CredentialCipher:
    def __init__(self, *, keys: KeyEncryptionProvider) -> None:
        self._keys = keys

    async def encrypt(
        self,
        *,
        scope: CredentialScope,
        secrets: ProviderSecrets,
    ) -> EncryptedCredential:
        payload: dict[str, str] = {}
        for name in CREDENTIAL_FIELDS:
            value = getattr(secrets, name)
            if value is not None:
                if not value.get_secret_value():
                    raise ValueError("Empty credential field")
                payload[name] = value.get_secret_value()
        raw = json.dumps(payload, separators=(",", ":")).encode()
        if not payload or len(raw) > MAX_CREDENTIAL_BYTES:
            raise ValueError("Invalid credential payload")
        context = credential_context(scope)
        dek = token_bytes(AES_KEY_BYTES)
        nonce = token_bytes(GCM_NONCE_BYTES)
        wrapped = await self._keys.wrap(key=dek, context=context)
        return EncryptedCredential(
            scope=scope,
            ciphertext=AESGCM(dek).encrypt(nonce, raw, context),
            nonce=nonce,
            wrapped_dek=wrapped,
            kek_id=self._keys.key_id,
        )

    async def decrypt(self, *, credential: EncryptedCredential) -> ProviderSecrets:
        context = credential_context(credential.scope)
        dek = await self._keys.unwrap(
            wrapped=credential.wrapped_dek,
            key_id=credential.kek_id,
            context=context,
        )
        try:
            raw = AESGCM(dek).decrypt(credential.nonce, credential.ciphertext, context)
            payload = json.loads(raw)
            if (
                not isinstance(payload, dict)
                or not payload
                or len(raw) > MAX_CREDENTIAL_BYTES
                or not set(payload) <= set(CREDENTIAL_FIELDS)
                or any(not isinstance(value, str) or not value for value in payload.values())
            ):
                raise ValueError("Invalid credential payload")
            return ProviderSecrets(
                username=SecretStr(payload["username"]) if "username" in payload else None,
                password=SecretStr(payload["password"]) if "password" in payload else None,
                api_key=SecretStr(payload["api_key"]) if "api_key" in payload else None,
                client_id=SecretStr(payload["client_id"]) if "client_id" in payload else None,
                client_secret=SecretStr(payload["client_secret"])
                if "client_secret" in payload
                else None,
            )
        except (InvalidTag, ValueError, TypeError):
            raise CredentialIntegrityError("Credential integrity check failed") from None
