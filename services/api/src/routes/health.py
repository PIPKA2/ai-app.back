from fastapi import APIRouter

from .dependencies import ControlInfoDep, GatewayInfoDep

public_router = APIRouter()
internal_router = APIRouter()


@public_router.get("/health/live")
async def gateway_live(info: GatewayInfoDep) -> dict[str, str]:
    return {"status": "alive", "service": info.name}


@internal_router.get("/health/live")
async def control_live(info: ControlInfoDep) -> dict[str, str]:
    return {"status": "alive", "service": info.name}
