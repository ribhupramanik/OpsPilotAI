import pytest
from pydantic import SecretStr, ValidationError

from app.core.database_config import DatabaseSettings


@pytest.fixture(autouse=True)
def clear_database_environment(monkeypatch):
    variables = (
        "OPSPILOT_POSTGRES_HOST",
        "OPSPILOT_POSTGRES_PORT",
        "OPSPILOT_POSTGRES_DATABASE",
        "OPSPILOT_POSTGRES_USERNAME",
        "OPSPILOT_POSTGRES_PASSWORD",
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        "OPSPILOT_POSTGRES_APP_PASSWORD",
    )

    for variable in variables:
        monkeypatch.delenv(variable, raising=False)


def test_default_database_connection_settings(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-application-password",
    )

    settings = DatabaseSettings(_env_file=None)

    assert settings.host == "127.0.0.1"
    assert settings.port == 5433
    assert settings.database == "opspilot"
    assert settings.username == "opspilot_app"


def test_database_settings_load_environment_overrides(monkeypatch):
    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", "postgres")
    monkeypatch.setenv("OPSPILOT_POSTGRES_PORT", "5432")
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-application-password",
    )

    settings = DatabaseSettings(_env_file=None)

    assert settings.host == "postgres"
    assert settings.port == 5432


def test_database_password_is_required():
    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)


@pytest.mark.parametrize("password", ["", " ", "   "])
def test_database_password_rejects_blank_values(
    monkeypatch,
    password,
):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        password,
    )

    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)


def test_database_password_is_protected(monkeypatch):
    password = "sensitive-test-password"

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        password,
    )

    settings = DatabaseSettings(_env_file=None)

    assert isinstance(settings.app_password, SecretStr)
    assert settings.app_password.get_secret_value() == password
    assert password not in repr(settings)
    assert password not in str(settings)
    assert password not in settings.model_dump_json()


@pytest.mark.parametrize("port", ["0", "-1", "65536", "invalid"])
def test_database_settings_reject_invalid_ports(
    monkeypatch,
    port,
):
    monkeypatch.setenv("OPSPILOT_POSTGRES_PORT", port)
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-application-password",
    )

    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)


@pytest.mark.parametrize("host", ["", " ", "   "])
def test_database_settings_reject_blank_hosts(
    monkeypatch,
    host,
):
    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", host)
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-application-password",
    )

    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)


@pytest.mark.parametrize(
    "username",
    ["opspilot_admin", "opspilot_migrator", "postgres"],
)
def test_database_settings_reject_privileged_usernames(
    monkeypatch,
    username,
):
    monkeypatch.setenv("OPSPILOT_POSTGRES_USERNAME", username)
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-application-password",
    )

    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)


def test_database_settings_do_not_use_privileged_passwords(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PASSWORD",
        "test-administrator-password",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        "test-migration-password",
    )

    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)
