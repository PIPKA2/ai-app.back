from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class ErrorSpec:
    status_code: int
    code: str
    message: str
    headers: tuple[tuple[str, str], ...] = ()
