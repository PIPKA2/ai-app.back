from typing import Protocol


class Readiness(Protocol):
    async def check(self) -> dict[str, bool]: ...
