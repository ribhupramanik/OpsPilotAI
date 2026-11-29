from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.engine import Engine

from app import main
from app.core.config import Settings
from app.core.database_config import DatabaseSettings


@pytest.fixture
def database_environment(monkeypatch):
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
        "opspilot",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_USERNAME",
        "opspilot_app",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-application-password",
    )


@pytest.fixture
def database_resources(monkeypatch):
    engine = Mock(spec=Engine)
    factory = Mock()

    engine_builder = Mock(return_value=engine)
    factory_builder = Mock(return_value=factory)

    monkeypatch.setattr(
        main,
        "create_database_engine",
        engine_builder,
    )

    monkeypatch.setattr(
        main,
        "create_session_factory",
        factory_builder,
    )

    return engine, factory, engine_builder, factory_builder


def test_database_disabled_by_default(monkeypatch):
    monkeypatch.delenv(
        "OPSPILOT_DATABASE_ENABLED",
        raising=False,
    )

    settings = Settings(_env_file=None)

    assert settings.database_enabled is False


def test_database_activation_environment_override(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_DATABASE_ENABLED",
        "true",
    )

    settings = Settings(_env_file=None)

    assert settings.database_enabled is True


def test_database_activation_rejects_invalid_value(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_DATABASE_ENABLED",
        "invalid",
    )

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_enabled_database_loads_environment_at_startup(
    monkeypatch,
    database_environment,
    database_resources,
):
    engine, factory, engine_builder, factory_builder = database_resources

    monkeypatch.setenv(
        "OPSPILOT_DATABASE_ENABLED",
        "true",
    )

    application = main.create_app(
        settings=Settings(_env_file=None),
    )

    engine_builder.assert_not_called()

    with TestClient(application):
        engine_builder.assert_called_once()

        loaded_settings = engine_builder.call_args.args[0]

        assert isinstance(loaded_settings, DatabaseSettings)
        assert loaded_settings.host == "postgres"
        assert loaded_settings.port == 5432
        assert loaded_settings.database == "opspilot"
        assert loaded_settings.username == "opspilot_app"
        assert (
            loaded_settings.app_password.get_secret_value()
            == "test-application-password"
        )

        factory_builder.assert_called_once_with(engine)

        assert application.state.session_factory is factory

    engine.dispose.assert_called_once_with()


def test_enabled_database_rejects_blank_password_at_startup(
    monkeypatch,
    database_environment,
    database_resources,
):
    _, _, engine_builder, _ = database_resources

    monkeypatch.setenv(
        "OPSPILOT_DATABASE_ENABLED",
        "true",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "",
    )

    application = main.create_app(
        settings=Settings(_env_file=None),
    )

    with pytest.raises(ValidationError):
        with TestClient(application):
            pytest.fail("Application startup should fail")

    engine_builder.assert_not_called()


def test_disabled_database_does_not_require_credentials(
    monkeypatch,
    database_resources,
):
    _, _, engine_builder, factory_builder = database_resources

    monkeypatch.setenv(
        "OPSPILOT_DATABASE_ENABLED",
        "false",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "",
    )

    application = main.create_app(
        settings=Settings(_env_file=None),
    )

    with TestClient(application) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        assert application.state.session_factory is None

    engine_builder.assert_not_called()
    factory_builder.assert_not_called()


def test_explicit_database_settings_take_precedence(
    monkeypatch,
    database_environment,
    database_resources,
):
    engine, _, engine_builder, _ = database_resources

    explicit_settings = DatabaseSettings(
        host="127.0.0.1",
        port=5433,
        database="opspilot",
        username="opspilot_app",
        app_password="explicit-test-password",
        _env_file=None,
    )

    monkeypatch.setenv(
        "OPSPILOT_DATABASE_ENABLED",
        "true",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "",
    )

    application = main.create_app(
        settings=Settings(_env_file=None),
        database_settings=explicit_settings,
    )

    with TestClient(application):
        engine_builder.assert_called_once_with(
            explicit_settings,
        )

    engine.dispose.assert_called_once_with()
