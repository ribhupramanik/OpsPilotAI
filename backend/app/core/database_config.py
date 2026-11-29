from typing import Annotated, Literal

from pydantic import Field, SecretStr, StringConstraints, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_POSTGRES_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    host: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1),
    ] = "127.0.0.1"

    port: int = Field(default=5433, ge=1, le=65535)

    database: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1),
    ] = "opspilot"

    username: Literal["opspilot_app"] = "opspilot_app"

    app_password: SecretStr

    @field_validator("app_password")
    @classmethod
    def validate_app_password(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Database application password must not be blank")

        return value
