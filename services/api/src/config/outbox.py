from ai_config import BSettings
from ai_config.options import PostgreSQLOptions, RabbitMQOptions
from pydantic import Field, SecretStr


class OutboxConfig(BSettings):
    postgres_host: str = Field(min_length=1)
    postgres_db: str = Field(min_length=1)
    postgres_core_user: str = Field(min_length=1)
    postgres_core_password: SecretStr = Field(min_length=1)
    rabbitmq_host: str = Field(min_length=1)
    rabbitmq_user: str = Field(min_length=1)
    rabbitmq_password: SecretStr = Field(min_length=1)
    rabbitmq_port: int = Field(default=5672, ge=1, le=65535)
    rabbitmq_virtualhost: str = "/"
    rabbitmq_ssl: bool = False

    @property
    def postgres(self) -> PostgreSQLOptions:
        return PostgreSQLOptions(
            host=self.postgres_host,
            database=self.postgres_db,
            username=self.postgres_core_user,
            password=self.postgres_core_password,
        )

    @property
    def rabbitmq(self) -> RabbitMQOptions:
        return RabbitMQOptions(
            host=self.rabbitmq_host,
            username=self.rabbitmq_user,
            password=self.rabbitmq_password,
            port=self.rabbitmq_port,
            virtualhost=self.rabbitmq_virtualhost,
            ssl=self.rabbitmq_ssl,
        )
