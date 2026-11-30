import pytest
from pydantic import SecretStr, ValidationError

from app.core.migration_config import (
    MigrationDatabaseSettings,
    build_migration_database_url,
)


@pytest.fixture(autouse=True)
def isolated_database_environment(monkeypatch):
    variables = (
        "OPSPILOT_POSTGRES_HOST",
        "OPSPILOT_POSTGRES_PORT",
        "OPSPILOT_POSTGRES_DATABASE",
        "OPSPILOT_POSTGRES_USERNAME",
        "OPSPILOT_POSTGRES_MIGRATOR_USERNAME",
        "OPSPILOT_POSTGRES_PASSWORD",
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        "OPSPILOT_POSTGRES_APP_PASSWORD",
    )

    for variable in variables:
        monkeypatch.delenv(
            variable,
            raising=False,
        )


def test_migration_database_default_settings(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        "test-migration-password",
    )

    settings = MigrationDatabaseSettings(
        _env_file=None,
    )

    assert settings.host == "127.0.0.1"
    assert settings.port == 5433
    assert settings.database == "opspilot"
    assert settings.username == "opspilot_migrator"


def test_migration_database_environment_configuration(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_HOST",
        "postgres",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PORT",
        "5432",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_DATABASE",
        "opspilot_test",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_USERNAME",
        "opspilot_app",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_USERNAME",
        "opspilot_admin",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        "test-migration-password",
    )

    settings = MigrationDatabaseSettings(
        _env_file=None,
    )

    assert settings.host == "postgres"
    assert settings.port == 5432
    assert settings.database == "opspilot_test"
    assert settings.username == "opspilot_migrator"


def test_migration_password_has_no_privileged_or_app_fallback(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PASSWORD",
        "administrator-password",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "application-password",
    )

    with pytest.raises(ValidationError):
        MigrationDatabaseSettings(
            _env_file=None,
        )


@pytest.mark.parametrize(
    "password",
    ["", " ", "   "],
)
def test_migration_password_rejects_blank_values(
    monkeypatch,
    password,
):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        password,
    )

    with pytest.raises(ValidationError):
        MigrationDatabaseSettings(
            _env_file=None,
        )


def test_migration_password_is_masked(monkeypatch):
    password = "sensitive-migration-password"

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        password,
    )

    settings = MigrationDatabaseSettings(
        _env_file=None,
    )

    assert isinstance(
        settings.migrator_password,
        SecretStr,
    )

    assert settings.migrator_password.get_secret_value() == password

    assert password not in repr(settings)
    assert password not in str(settings)
    assert password not in settings.model_dump_json()

    assert not hasattr(settings, "app_password")


def test_build_migration_database_url(monkeypatch):
    password = "migration@password:/#123%"

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        password,
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_HOST",
        "postgres",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PORT",
        "5432",
    )

    settings = MigrationDatabaseSettings(
        _env_file=None,
    )

    url = build_migration_database_url(settings)

    assert url.drivername == "postgresql+psycopg"
    assert url.username == "opspilot_migrator"
    assert url.password == password
    assert url.host == "postgres"
    assert url.port == 5432
    assert url.database == "opspilot"

    assert password not in str(url)
    assert password not in repr(url)
    assert "***" in str(url)
