import uvicorn

from ..types.dataclasses.server import ServerConfig


def main() -> None:
    config = ServerConfig.from_env(default_port=8001)
    uvicorn.run(
        "ai_api.app:create_control",
        factory=True,
        host=config.host,
        port=config.port,
    )
