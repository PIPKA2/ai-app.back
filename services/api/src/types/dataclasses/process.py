from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    name: str
