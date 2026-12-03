import re
from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class OperatorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_OPERATOR_",
        env_file=PROJECT_ROOT / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    token: SecretStr | None = None
    reviewer_id: str | None = None

    @field_validator("token")
    @classmethod
    def validate_token(
        cls,
        value: SecretStr | None,
    ) -> SecretStr | None:
        if value is None:
            return None

        token = value.get_secret_value()

        if re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token) is None:
            raise ValueError("Invalid operator token format")

        return value

    @field_validator("reviewer_id")
    @classmethod
    def validate_reviewer_id(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        if (
            not value.strip()
            or value != value.strip()
            or len(value) > 255
            or not value.isprintable()
        ):
            raise ValueError("Invalid operator reviewer identity")

        return value


@lru_cache
def get_operator_settings() -> OperatorSettings:
    return OperatorSettings()
