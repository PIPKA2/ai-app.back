from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import Depends, Request

from ..lifespan import Readiness, Resources
from ..uow import UnitOfWorkFactory


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    name: str


def gateway_info() -> ProcessInfo:
    return ProcessInfo(name="gateway")


def control_info() -> ProcessInfo:
    return ProcessInfo(name="control-api")


GatewayInfoDep = Annotated[ProcessInfo, Depends(gateway_info)]
ControlInfoDep = Annotated[ProcessInfo, Depends(control_info)]


def get_resources(request: Request) -> Resources:
    return cast(Resources, request.app.state.resources)


ResourcesDep = Annotated[Resources, Depends(get_resources)]


def get_readiness(resources: ResourcesDep) -> Readiness:
    return resources.readiness


ReadinessDep = Annotated[Readiness, Depends(get_readiness)]


def get_uow(resources: ResourcesDep) -> UnitOfWorkFactory:
    return UnitOfWorkFactory(sessions=resources.sessions)


UnitOfWorkDep = Annotated[UnitOfWorkFactory, Depends(get_uow)]
