from fastapi import FastAPI

from platform_core.api.dependencies.health import ControlInfoDep, GatewayInfoDep


def create_gateway() -> FastAPI:
    app = FastAPI(title="AI Generation Platform", version="0.1.0")

    @app.get("/health/live")
    async def live(info: GatewayInfoDep) -> dict[str, str]:
        return {"status": "alive", "service": info.name}

    return app


def create_control() -> FastAPI:
    app = FastAPI(title="AI Generation Control", version="0.1.0")

    @app.get("/health/live")
    async def live(info: ControlInfoDep) -> dict[str, str]:
        return {"status": "alive", "service": info.name}

    return app
