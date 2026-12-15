from typing import Self

from ai_config import BSettings
from ai_config.options import PostgreSQLOptions, RabbitMQOptions
from pydantic import Field, SecretStr


class ReplayConfig(BSettings):
    replay_postgres_host: str = Field(min_length=1)
    replay_postgres_db: str = Field(min_length=1)
    replay_postgres_user: str = Field(min_length=1)
    replay_postgres_password: SecretStr = Field(min_length=1)
    replay_postgres_port: int = Field(default=5432, ge=1, le=65535)
    replay_rabbitmq_host: str = Field(min_length=1)
    replay_rabbitmq_user: str = Field(min_length=1)
    replay_rabbitmq_password: SecretStr = Field(min_length=1)
    replay_rabbitmq_port: int = Field(default=5672, ge=1, le=65535)
    replay_rabbitmq_vhost: str = "/"
    replay_rabbitmq_ssl: bool = False

    @classmethod
    def from_env(cls) -> Self:
        return cls()  # type: ignore[call-arg]  # Required fields are loaded from env.

    @property
    def postgres(self) -> PostgreSQLOptions:
        return PostgreSQLOptions(
            host=self.replay_postgres_host,
            database=self.replay_postgres_db,
            username=self.replay_postgres_user,
            password=self.replay_postgres_password,
            port=self.replay_postgres_port,
            pool_size=1,
            max_overflow=0,
        )

    @property
    def rabbitmq(self) -> RabbitMQOptions:
        return RabbitMQOptions(
            host=self.replay_rabbitmq_host,
            username=self.replay_rabbitmq_user,
            password=self.replay_rabbitmq_password,
            port=self.replay_rabbitmq_port,
            virtualhost=self.replay_rabbitmq_vhost,
            ssl=self.replay_rabbitmq_ssl,
        )
