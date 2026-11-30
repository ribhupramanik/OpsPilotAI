from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import AuthenticationError, ConnectionError

from app.core.config import Settings
from app.core.database_config import DatabaseSettings
from app.core.redis_config import RedisSettings
from app.main import create_app


@pytest.fixture
def redis_settings():
    return RedisSettings(
        password="test-password",
        _env_file=None,
    )


@pytest.fixture
def redis_client(monkeypatch):
    client = MagicMock()
    client.ping.return_value = True

    monkeypatch.setattr(
        "app.main.create_redis_client",
        MagicMock(return_value=client),
        raising=False,
    )

    return client


def test_redis_disabled_by_default(monkeypatch):
    monkeypatch.delenv(
        "OPSPILOT_REDIS_ENABLED",
        raising=False,
    )

    settings = Settings(_env_file=None)

    assert settings.redis_enabled is False


def test_redis_enabled_from_environment(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_REDIS_ENABLED",
        "true",
    )

    settings = Settings(_env_file=None)

    assert settings.redis_enabled is True


def test_disabled_redis_does_not_create_client(monkeypatch):
    factory = MagicMock()

    monkeypatch.setattr(
        "app.main.create_redis_client",
        factory,
        raising=False,
    )

    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=False,
            _env_file=None,
        )
    )

    with TestClient(application) as client:
        assert application.state.redis_client is None

        response = client.get("/ready")

        assert "redis" not in response.json()

    factory.assert_not_called()


def test_redis_client_lifecycle(
    redis_settings,
    redis_client,
):
    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=True,
            _env_file=None,
        ),
        redis_settings=redis_settings,
    )

    assert application.state.redis_client is None

    with TestClient(application):
        assert application.state.redis_client is redis_client
        redis_client.close.assert_not_called()

    assert application.state.redis_client is None

    redis_client.close.assert_called_once_with()


def test_redis_settings_loaded_when_enabled(
    monkeypatch,
    redis_client,
):
    monkeypatch.setenv(
        "OPSPILOT_REDIS_PASSWORD",
        "test-password",
    )

    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=True,
            _env_file=None,
        )
    )

    with TestClient(application):
        assert application.state.redis_client is redis_client

    redis_client.close.assert_called_once_with()


def test_explicit_redis_settings_enable_client(
    redis_settings,
    redis_client,
):
    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=False,
            _env_file=None,
        ),
        redis_settings=redis_settings,
    )

    with TestClient(application):
        assert application.state.redis_client is redis_client


def test_readiness_with_available_redis(
    redis_settings,
    redis_client,
):
    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=True,
            _env_file=None,
        ),
        redis_settings=redis_settings,
    )

    session_factory = MagicMock()
    session_factory.return_value.execute.return_value.scalar_one.return_value = 1

    with TestClient(application) as client:
        application.state.session_factory = session_factory

        response = client.get("/ready")

        assert response.status_code == 200

        assert response.json() == {
            "status": "ready",
            "service": "opspilot-api",
            "database": "available",
            "redis": "available",
        }

    redis_client.ping.assert_called_once_with()


@pytest.mark.parametrize(
    "error",
    [ConnectionError, AuthenticationError],
)
def test_readiness_when_redis_is_unavailable(
    redis_settings,
    redis_client,
    error,
):
    redis_client.ping.side_effect = error("Redis unavailable")

    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=True,
            _env_file=None,
        ),
        redis_settings=redis_settings,
    )

    session_factory = MagicMock()
    session_factory.return_value.execute.return_value.scalar_one.return_value = 1

    with TestClient(application) as client:
        application.state.session_factory = session_factory

        response = client.get("/ready")

        assert response.status_code == 503

        assert response.json() == {
            "status": "not_ready",
            "service": "opspilot-api",
            "database": "available",
            "redis": "unavailable",
        }

        assert client.get("/health").status_code == 200


def test_redis_readiness_does_not_hide_database_unavailability(
    redis_settings,
    redis_client,
):
    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=True,
            _env_file=None,
        ),
        redis_settings=redis_settings,
    )

    with TestClient(application) as client:
        response = client.get("/ready")

        assert response.status_code == 503
        assert response.json()["database"] == "not_configured"
        assert response.json()["redis"] == "available"


def test_redis_enabled_without_client(
    redis_settings,
    redis_client,
):
    application = create_app(
        Settings(
            database_enabled=False,
            redis_enabled=True,
            _env_file=None,
        ),
        redis_settings=redis_settings,
    )

    with TestClient(application) as client:
        application.state.redis_client = None

        response = client.get("/ready")

        assert response.status_code == 503
        assert response.json()["redis"] == "unavailable"


def test_redis_startup_failure_disposes_database_engine(
    monkeypatch,
    redis_settings,
):
    engine = MagicMock()

    monkeypatch.setattr(
        "app.main.create_database_engine",
        MagicMock(return_value=engine),
    )

    monkeypatch.setattr(
        "app.main.create_session_factory",
        MagicMock(),
    )

    monkeypatch.setattr(
        "app.main.create_redis_client",
        MagicMock(side_effect=RuntimeError("Client creation failed")),
        raising=False,
    )

    application = create_app(
        Settings(
            database_enabled=True,
            redis_enabled=True,
            _env_file=None,
        ),
        database_settings=DatabaseSettings(
            app_password="database-test-password",
            _env_file=None,
        ),
        redis_settings=redis_settings,
    )

    with pytest.raises(
        RuntimeError,
        match="Client creation failed",
    ):
        with TestClient(application):
            pytest.fail("Application startup should fail")

    engine.dispose.assert_called_once_with()

    assert application.state.session_factory is None
    assert application.state.redis_client is None
