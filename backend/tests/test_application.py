from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings


def test_create_app_uses_provided_settings():
    from app.main import create_app

    settings = Settings(
        app_name="OpsPilot Test",
        app_version="0.2.0",
        environment="testing",
        debug=True,
        _env_file=None,
    )

    application = create_app(settings)

    assert isinstance(application, FastAPI)
    assert application.title == "OpsPilot Test"
    assert application.version == "0.2.0"
    assert application.debug is True
    assert application.state.settings is settings


def test_create_app_uses_default_settings(monkeypatch):
    from app import main

    settings = Settings(
        app_name="OpsPilot Default Test",
        app_version="0.3.0",
        environment="testing",
        debug=False,
        _env_file=None,
    )

    monkeypatch.setattr(main, "get_settings", lambda: settings)

    application = main.create_app()

    assert application.title == "OpsPilot Default Test"
    assert application.version == "0.3.0"
    assert application.debug is False


def test_create_app_returns_independent_instances():
    from app.main import create_app

    settings = Settings(environment="testing", _env_file=None)

    first_application = create_app(settings)
    second_application = create_app(settings)

    assert first_application is not second_application


def test_create_app_preserves_health_endpoint():
    from app.main import create_app

    settings = Settings(environment="testing", _env_file=None)
    application = create_app(settings)

    with TestClient(application) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "opspilot-api",
    }
