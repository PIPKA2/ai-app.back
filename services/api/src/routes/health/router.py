from fastapi import APIRouter, Response

from .dependencies import ControlInfoDep, GatewayInfoDep, ReadinessDep
from .dto import LivenessResponse, ReadinessResponse

public_router = APIRouter(tags=["Health"])
internal_router = APIRouter(tags=["Health"])


@public_router.get("/health/live")
async def gateway_live(info: GatewayInfoDep) -> LivenessResponse:
    return LivenessResponse(service=info.name)


@internal_router.get("/health/live")
async def control_live(info: ControlInfoDep) -> LivenessResponse:
    return LivenessResponse(service=info.name)


@public_router.get("/health/ready")
@internal_router.get("/health/ready")
async def readiness(response: Response, checker: ReadinessDep) -> ReadinessResponse:
    checks = await checker.check()
    ready = bool(checks) and all(checks.values())
    response.status_code = 200 if ready else 503
    return ReadinessResponse(status="ready" if ready else "unready", checks=checks)
