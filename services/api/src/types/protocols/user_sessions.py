from typing import Protocol


class SessionRedis(Protocol):
    async def eval(self, script: str, numkeys: int, *args: object) -> object: ...
