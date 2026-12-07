from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class ServiceEndpoints(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_SERVICE_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
        frozen=True,
    )

    network: Literal["host", "compose"] = "host"

    @property
    def demo_url(self) -> str:
        if self.network == "compose":
            return "http://demo-api:8000"

        return "http://127.0.0.1:8002"

    @property
    def prometheus_url(self) -> str:
        if self.network == "compose":
            return "http://prometheus:9090"

        return "http://127.0.0.1:9090"

    @property
    def loki_url(self) -> str:
        if self.network == "compose":
            return "http://loki:3100"

        return "http://127.0.0.1:3100"
