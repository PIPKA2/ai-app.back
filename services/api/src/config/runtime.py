from ai_config.options import RedisOptions
from pydantic import Field, SecretStr

from .outbox import OutboxConfig


class ControlRuntimeConfig(OutboxConfig):
    redis_runtime_host: str = Field(min_length=1)
    redis_runtime_password: SecretStr = Field(min_length=1)
    redis_runtime_port: int = Field(default=6379, ge=1, le=65535)
    dispatch_interval: float = Field(default=1.0, gt=0, le=3600, allow_inf_nan=False)
    outbox_interval: float = Field(default=1.0, gt=0, le=3600, allow_inf_nan=False)
    recovery_interval: float = Field(default=5.0, gt=0, le=3600, allow_inf_nan=False)
    settlement_interval: float = Field(default=1.0, gt=0, le=3600, allow_inf_nan=False)

    @property
    def redis_runtime(self) -> RedisOptions:
        return RedisOptions(
            host=self.redis_runtime_host, port=self.redis_runtime_port,
            password=self.redis_runtime_password,
        )
