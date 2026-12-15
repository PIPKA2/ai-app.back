from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True, slots=True)
class RuntimeJob:
    name: str
    operation: Callable[[], Awaitable[object]]
    interval: float

    def __post_init__(self) -> None:
        if not isfinite(self.interval) or self.interval <= 0:
            raise ValueError("Runtime interval must be finite and positive")
