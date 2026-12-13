from typing import Protocol


class KeyEncryptionProvider(Protocol):
    @property
    def key_id(self) -> str: ...

    async def wrap(self, *, key: bytes, context: bytes) -> bytes: ...

    async def unwrap(self, *, wrapped: bytes, key_id: str, context: bytes) -> bytes: ...
