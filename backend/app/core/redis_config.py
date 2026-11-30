from typing import Annotated

from pydantic import (
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class RedisSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_REDIS_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    host: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1),
    ] = "127.0.0.1"

    port: int = Field(default=6379, ge=1, le=65535)

    password: SecretStr

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Redis password must not be blank")

        return value

