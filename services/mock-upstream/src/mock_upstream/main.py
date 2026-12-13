import uvicorn
from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Test-only mock upstream", version="0.1.0")

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive", "service": "mock-upstream"}

    return app


def main() -> None:
    uvicorn.run("mock_upstream.main:create_app", factory=True, host="0.0.0.0", port=8000)
