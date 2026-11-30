from typing import Annotated, ClassVar, Literal

from pydantic import Field, SecretStr, StringConstraints, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from app.core.config import PROJECT_ROOT


class MigrationDatabaseSettings(BaseSettings):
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

    username: ClassVar[Literal["opspilot_migrator"]] = "opspilot_migrator"

    migrator_password: SecretStr

    @field_validator("migrator_password")
    @classmethod
    def validate_migrator_password(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Database migration password must not be blank")

        return value


def build_migration_database_url(
    settings: MigrationDatabaseSettings,
) -> URL:
    return URL.create(
        drivername="postgresql+psycopg",
        username=settings.username,
        password=settings.migrator_password.get_secret_value(),
        host=settings.host,
        port=settings.port,
        database=settings.database,
    )
