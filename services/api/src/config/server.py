from dataclasses import dataclass
from os import getenv
from typing import Self


@dataclass(frozen=True, slots=True)
class ServerConfig:
    host: str
    port: int

    @classmethod
    def from_env(cls, *, default_port: int) -> Self:
        port = int(getenv("PORT", str(default_port)))
        if not 1 <= port <= 65535:
            raise ValueError("Invalid PORT")
        return cls(host=getenv("HOST", "0.0.0.0"), port=port)
