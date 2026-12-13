from typing import Annotated

from fastapi import Depends

from ..types.protocols.readiness import Readiness
from ..types.dataclasses.resources import Resources
from ..errors.identity import AuthUnavailable
from ..services.passwords import PasswordService
from ..uow import UnitOfWorkFactory
from ..types.dataclasses.process import ProcessInfo


def gateway_info() -> ProcessInfo:
    return ProcessInfo(name="gateway")


def control_info() -> ProcessInfo:
    return ProcessInfo(name="control-api")


GatewayInfoDep = Annotated[ProcessInfo, Depends(gateway_info)]
ControlInfoDep = Annotated[ProcessInfo, Depends(control_info)]


async def get_resources() -> Resources:
    # Bound by the application factory to its lifespan scope.
    raise AuthUnavailable()


async def get_password_service() -> PasswordService:
    raise AuthUnavailable()


PasswordServiceDep = Annotated[PasswordService, Depends(get_password_service)]


ResourcesDep = Annotated[Resources, Depends(get_resources)]


def get_readiness(resources: ResourcesDep) -> Readiness:
    return resources.readiness


ReadinessDep = Annotated[Readiness, Depends(get_readiness)]


def get_uow(resources: ResourcesDep) -> UnitOfWorkFactory:
    return UnitOfWorkFactory(sessions=resources.sessions)


UnitOfWorkDep = Annotated[UnitOfWorkFactory, Depends(get_uow)]
