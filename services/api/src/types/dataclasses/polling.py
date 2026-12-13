from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class PollTransition:
    attempt_status: str

    generation_status: str

    error_code: str | None = None
