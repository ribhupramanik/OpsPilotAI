import pytest
from pydantic import SecretStr, ValidationError

from app.core.redis_config import RedisSettings


@pytest.fixture(autouse=True)
def clear_redis_environment(monkeypatch):
    for variable in (
        "OPSPILOT_REDIS_HOST",
        "OPSPILOT_REDIS_PORT",
        "OPSPILOT_REDIS_PASSWORD",
    ):
        monkeypatch.delenv(variable, raising=False)


def test_redis_settings_defaults(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_REDIS_PASSWORD",
        "test-password",
    )

    settings = RedisSettings(_env_file=None)

    assert settings.host == "127.0.0.1"
    assert settings.port == 6379


def test_redis_settings_environment_overrides(monkeypatch):
    monkeypatch.setenv("OPSPILOT_REDIS_HOST", "redis")
    monkeypatch.setenv("OPSPILOT_REDIS_PORT", "6380")
    monkeypatch.setenv(
        "OPSPILOT_REDIS_PASSWORD",
        "test-password",
    )

    settings = RedisSettings(_env_file=None)

    assert settings.host == "redis"
    assert settings.port == 6380


def test_redis_password_is_required():
    with pytest.raises(ValidationError):
        RedisSettings(_env_file=None)


@pytest.mark.parametrize("password", ["", " ", "   "])
def test_redis_rejects_blank_password(monkeypatch, password):
    monkeypatch.setenv(
        "OPSPILOT_REDIS_PASSWORD",
        password,
    )

    with pytest.raises(ValidationError):
        RedisSettings(_env_file=None)


def test_redis_password_is_protected(monkeypatch):
    password = "redis-test-secret"

    monkeypatch.setenv(
        "OPSPILOT_REDIS_PASSWORD",
        password,
    )

    settings = RedisSettings(_env_file=None)

    assert isinstance(settings.password, SecretStr)
    assert settings.password.get_secret_value() == password
    assert password not in repr(settings)
    assert password not in str(settings)
    assert password not in settings.model_dump_json()


@pytest.mark.parametrize("port", ["0", "65536"])
def test_redis_rejects_invalid_port(monkeypatch, port):
    monkeypatch.setenv("OPSPILOT_REDIS_PORT", port)
    monkeypatch.setenv(
        "OPSPILOT_REDIS_PASSWORD",
        "test-password",
    )

    with pytest.raises(ValidationError):
        RedisSettings(_env_file=None)


def test_redis_rejects_blank_host(monkeypatch):
    monkeypatch.setenv("OPSPILOT_REDIS_HOST", "   ")
    monkeypatch.setenv(
        "OPSPILOT_REDIS_PASSWORD",
        "test-password",
    )

    with pytest.raises(ValidationError):
        RedisSettings(_env_file=None)
