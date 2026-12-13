from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    name: str


def gateway_info() -> ProcessInfo:
    return ProcessInfo(name="gateway")


def control_info() -> ProcessInfo:
    return ProcessInfo(name="control-api")


GatewayInfoDep = Annotated[ProcessInfo, Depends(gateway_info)]
ControlInfoDep = Annotated[ProcessInfo, Depends(control_info)]
