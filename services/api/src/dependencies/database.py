from typing import Annotated

from fastapi import Depends

from ..datasources.postgresql.uow import UnitOfWorkFactory
from ..types.protocols.uow import UnitOfWorkProtocol
from .resources import ResourcesDep


def get_uow(resources: ResourcesDep) -> UnitOfWorkProtocol:
    return UnitOfWorkFactory(sessions=resources.sessions)


UnitOfWorkDep = Annotated[UnitOfWorkProtocol, Depends(get_uow)]
