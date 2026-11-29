from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError, SQLAlchemyError, TimeoutError
from sqlalchemy.orm import Session

from app import main
from app.core.database_config import DatabaseSettings


@pytest.fixture
def configured_app(monkeypatch):
    settings = DatabaseSettings(
        host="127.0.0.1",
        port=5433,
        database="opspilot",
        username="opspilot_app",
        app_password="test-application-password",
        _env_file=None,
    )

    engine = Mock(spec=Engine)
    session = Mock(spec=Session)
    factory = Mock(return_value=session)

    session.execute.return_value.scalar_one.return_value = 1

    monkeypatch.setattr(
        main,
        "create_database_engine",
        Mock(return_value=engine),
    )

    monkeypatch.setattr(
        main,
        "create_session_factory",
        Mock(return_value=factory),
    )

    application = main.create_app(
        database_settings=settings,
    )

    return application, session, factory


def test_readiness_returns_503_when_database_not_configured():
    application = main.create_app()

    with TestClient(application) as client:
        response = client.get("/ready")

        assert response.status_code == 503
        assert response.json() == {
            "status": "not_ready",
            "service": "opspilot-api",
            "database": "not_configured",
        }

        assert client.get("/health").status_code == 200


def test_readiness_returns_200_when_database_available(
    configured_app,
):
    application, session, factory = configured_app

    with TestClient(application) as client:
        response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "service": "opspilot-api",
        "database": "available",
    }

    factory.assert_called_once_with()
    session.execute.assert_called_once()

    statement = session.execute.call_args.args[0]

    assert str(statement) == "SELECT 1"

    session.execute.return_value.scalar_one.assert_called_once_with()
    session.commit.assert_not_called()
    session.close.assert_called_once_with()


@pytest.mark.parametrize(
    "error",
    [
        OperationalError(
            "SELECT 1",
            {},
            RuntimeError("sensitive-database-error"),
        ),
        TimeoutError("sensitive-database-error"),
    ],
    ids=["connection-error", "pool-timeout"],
)
def test_readiness_returns_503_when_database_unavailable(
    configured_app,
    error,
):
    application, session, factory = configured_app

    session.execute.side_effect = error

    with TestClient(application) as client:
        response = client.get("/ready")
        health_response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "service": "opspilot-api",
        "database": "unavailable",
    }

    assert "sensitive-database-error" not in response.text
    assert "test-application-password" not in response.text

    assert health_response.status_code == 200

    factory.assert_called_once_with()
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()
    session.commit.assert_not_called()


def test_readiness_rejects_unexpected_database_result(
    configured_app,
):
    application, session, _ = configured_app

    session.execute.return_value.scalar_one.return_value = 0

    with TestClient(application) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "service": "opspilot-api",
        "database": "unavailable",
    }

    session.close.assert_called_once_with()
    session.commit.assert_not_called()


def test_readiness_handles_session_creation_failure(
    configured_app,
):
    application, session, factory = configured_app

    factory.side_effect = SQLAlchemyError("Session creation failed")

    with TestClient(application) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "service": "opspilot-api",
        "database": "unavailable",
    }

    factory.assert_called_once_with()
    session.execute.assert_not_called()


def test_readiness_handles_session_cleanup_failure(
    configured_app,
):
    application, session, _ = configured_app

    session.close.side_effect = SQLAlchemyError("Session cleanup failed")

    with TestClient(application) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "service": "opspilot-api",
        "database": "unavailable",
    }

    session.close.assert_called_once_with()
    session.commit.assert_not_called()
