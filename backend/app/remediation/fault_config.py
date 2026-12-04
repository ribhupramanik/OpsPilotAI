from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class FaultCaptureSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_DEMO_",
        env_file=PROJECT_ROOT / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    fault_token: SecretStr | None = None

    @field_validator("fault_token")
    @classmethod
    def validate_fault_token(
        cls,
        value: SecretStr | None,
    ) -> SecretStr | None:
        if value is None:
            return None

        token = value.get_secret_value()

        if (
            not token.strip()
            or token != token.strip()
            or not token.isascii()
            or not token.isprintable()
        ):
            raise ValueError("Invalid fault control token")

        return value
