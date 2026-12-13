from fastapi import APIRouter, Response

from .dependencies import ControlInfoDep, GatewayInfoDep, ReadinessDep

public_router = APIRouter()
internal_router = APIRouter()


@public_router.get("/health/live")
async def gateway_live(info: GatewayInfoDep) -> dict[str, str]:
    return {"status": "alive", "service": info.name}


@internal_router.get("/health/live")
async def control_live(info: ControlInfoDep) -> dict[str, str]:
    return {"status": "alive", "service": info.name}


@public_router.get("/health/ready")
@internal_router.get("/health/ready")
async def readiness(response: Response, checker: ReadinessDep) -> dict[str, object]:
    checks = await checker.check()
    ready = bool(checks) and all(checks.values())
    response.status_code = 200 if ready else 503
    return {"status": "ready" if ready else "unready", "checks": checks}
