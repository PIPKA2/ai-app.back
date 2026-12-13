from typing import Literal

from ai_types.interfaces import BModel


class LivenessResponse(BModel):
    status: Literal["alive"] = "alive"
    service: str


class ReadinessResponse(BModel):
    status: Literal["ready", "unready"]
    checks: dict[str, bool]
