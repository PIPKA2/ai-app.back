from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)


class BSettings(BaseSettings):
    # Runtime environment only: no automatic credential-file loading.
    model_config = SettingsConfigDict(
        env_nested_delimiter="__",
        extra="forbid",
        hide_input_in_errors=True,
    )
