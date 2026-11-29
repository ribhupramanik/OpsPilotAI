from typing import Annotated
from unittest.mock import Mock, call

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app import main
from app.api.dependencies import get_database_session
from app.core.database_config import DatabaseSettings


@pytest.fixture
def database_settings(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_HOST",
        "127.0.0.1",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PORT",
        "5433",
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

    return DatabaseSettings(_env_file=None)


def add_database_probe(app: FastAPI) -> list[Session]:
    received_sessions: list[Session] = []

    @app.get("/database-probe")
    def database_probe(
        session: Annotated[Session, Depends(get_database_session)],
    ):
        received_sessions.append(session)

        return {"status": "ok"}

    return received_sessions


def test_database_dependency_returns_503_when_not_configured():
    app = main.create_app()

    add_database_probe(app)

    with TestClient(app) as client:
        response = client.get("/database-probe")

        assert response.status_code == 503
        assert response.json() == {
            "detail": "Database is not configured",
        }

        health_response = client.get("/health")

        assert health_response.status_code == 200


def test_database_engine_lifespan(
    monkeypatch,
    database_settings,
):
    engine = Mock(spec=Engine)
    factory = Mock()

    create_engine_mock = Mock(return_value=engine)
    create_factory_mock = Mock(return_value=factory)

    monkeypatch.setattr(
        main,
        "create_database_engine",
        create_engine_mock,
        raising=False,
    )
    monkeypatch.setattr(
        main,
        "create_session_factory",
        create_factory_mock,
        raising=False,
    )

    app = main.create_app(
        database_settings=database_settings,
    )

    create_engine_mock.assert_not_called()

    with TestClient(app):
        create_engine_mock.assert_called_once_with(
            database_settings,
        )
        create_factory_mock.assert_called_once_with(engine)

        assert app.state.session_factory is factory

        engine.dispose.assert_not_called()

    engine.dispose.assert_called_once_with()

    assert app.state.session_factory is None


def test_database_dependency_creates_independent_request_sessions(
    monkeypatch,
    database_settings,
):
    engine = Mock(spec=Engine)

    first_session = Mock(spec=Session)
    second_session = Mock(spec=Session)

    factory = Mock(
        side_effect=[first_session, second_session],
    )

    monkeypatch.setattr(
        main,
        "create_database_engine",
        Mock(return_value=engine),
        raising=False,
    )
    monkeypatch.setattr(
        main,
        "create_session_factory",
        Mock(return_value=factory),
        raising=False,
    )

    app = main.create_app(
        database_settings=database_settings,
    )

    received_sessions = add_database_probe(app)

    with TestClient(app) as client:
        first_response = client.get("/database-probe")
        second_response = client.get("/database-probe")

        assert first_response.status_code == 200
        assert second_response.status_code == 200

        assert first_response.json() == {"status": "ok"}
        assert second_response.json() == {"status": "ok"}

    assert received_sessions == [
        first_session,
        second_session,
    ]

    assert factory.call_args_list == [
        call(),
        call(),
    ]

    first_session.close.assert_called_once_with()
    second_session.close.assert_called_once_with()

    first_session.commit.assert_not_called()
    second_session.commit.assert_not_called()

    first_session.rollback.assert_not_called()
    second_session.rollback.assert_not_called()


def test_database_engine_disposed_when_startup_fails(
    monkeypatch,
    database_settings,
):
    engine = Mock(spec=Engine)

    monkeypatch.setattr(
        main,
        "create_database_engine",
        Mock(return_value=engine),
        raising=False,
    )
    monkeypatch.setattr(
        main,
        "create_session_factory",
        Mock(side_effect=RuntimeError("Session factory initialization failed")),
        raising=False,
    )

    app = main.create_app(
        database_settings=database_settings,
    )

    with pytest.raises(
        RuntimeError,
        match="Session factory initialization failed",
    ):
        with TestClient(app):
            pytest.fail("Application startup should fail")

    engine.dispose.assert_called_once_with()


def test_database_dependency_rolls_back_on_exception():
    session = Mock(spec=Session)
    factory = Mock(return_value=session)

    app = FastAPI()
    app.state.session_factory = factory

    request = Request(
        {
            "type": "http",
            "app": app,
        }
    )

    dependency = get_database_session(request)

    assert next(dependency) is session

    error = ValueError("Database operation failed")

    with pytest.raises(ValueError) as exc_info:
        dependency.throw(error)

    assert exc_info.value is error

    assert session.method_calls == [
        call.rollback(),
        call.close(),
    ]

    session.commit.assert_not_called()
