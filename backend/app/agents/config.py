from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class LLMSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_LLM_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    groq_api_key: SecretStr = Field(
        validation_alias="GROQ_API_KEY",
    )

    model: Literal[
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
    ] = "openai/gpt-oss-20b"

    timeout_seconds: float = Field(
        default=30.0,
        ge=1.0,
        le=60.0,
        allow_inf_nan=False,
    )

    max_tokens: int = Field(
        default=4096,
        ge=256,
        le=8192,
    )

    @field_validator("groq_api_key")
    @classmethod
    def validate_groq_api_key(
        cls,
        value: SecretStr,
    ) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Groq API key must not be blank")

        return value
