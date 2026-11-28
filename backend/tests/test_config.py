import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.fixture(autouse=True)
def clear_settings_environment(monkeypatch):
    for name in (
        "APP_NAME",
        "APP_VERSION",
        "ENVIRONMENT",
        "DEBUG",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(f"OPSPILOT_{name}", raising=False)


def test_settings_default_values():
    settings = Settings(_env_file=None)

    assert settings.app_name == "OpsPilot AI"
    assert settings.app_version == "0.1.0"
    assert settings.environment == "development"
    assert settings.debug is False
    assert settings.log_level == "INFO"


def test_settings_load_environment_variables(monkeypatch):
    monkeypatch.setenv("OPSPILOT_APP_NAME", "OpsPilot Test")
    monkeypatch.setenv("OPSPILOT_APP_VERSION", "0.2.0")
    monkeypatch.setenv("OPSPILOT_ENVIRONMENT", "testing")
    monkeypatch.setenv("OPSPILOT_DEBUG", "true")
    monkeypatch.setenv("OPSPILOT_LOG_LEVEL", "DEBUG")

    settings = Settings(_env_file=None)

    assert settings.app_name == "OpsPilot Test"
    assert settings.app_version == "0.2.0"
    assert settings.environment == "testing"
    assert settings.debug is True
    assert settings.log_level == "DEBUG"


def test_settings_reject_invalid_environment():
    with pytest.raises(ValidationError):
        Settings(environment="invalid", _env_file=None)


def test_settings_reject_invalid_log_level():
    with pytest.raises(ValidationError):
        Settings(log_level="INVALID", _env_file=None)


def test_settings_reject_invalid_debug_value(monkeypatch):
    monkeypatch.setenv("OPSPILOT_DEBUG", "invalid")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
