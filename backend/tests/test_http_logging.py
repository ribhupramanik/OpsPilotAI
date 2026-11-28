import asyncio
import json
import math

import pytest
from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.background import BackgroundTask

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def application():
    settings = Settings(
        environment="testing",
        debug=False,
        log_level="INFO",
        _env_file=None,
    )

    return create_app(settings)


def read_http_logs(capsys):
    captured = capsys.readouterr()

    records = [json.loads(line) for line in captured.out.splitlines()]

    return [record for record in records if record.get("logger") == "opspilot.http"]


def test_successful_request_produces_structured_log(
    application,
    capsys,
):
    with TestClient(application) as client:
        capsys.readouterr()

        response = client.get("/health")

        records = read_http_logs(capsys)

    assert response.status_code == 200
    assert len(records) == 1

    record = records[0]

    assert record["level"] == "INFO"
    assert record["event"] == "http_request_completed"
    assert record["message"] == "HTTP request completed"
    assert record["service"] == "opspilot-api"
    assert record["method"] == "GET"
    assert record["path"] == "/health"
    assert record["status_code"] == 200
    assert record["request_id"] == response.headers["X-Request-ID"]
    assert isinstance(record["duration_ms"], (int, float))
    assert math.isfinite(record["duration_ms"])
    assert record["duration_ms"] >= 0


@pytest.mark.parametrize(
    ("path", "status_code", "expected_level", "expected_path"),
    [
        ("/missing-route", 404, "WARNING", "unmatched"),
        ("/unavailable", 503, "ERROR", "/unavailable"),
    ],
)
def test_http_logging_uses_appropriate_severity(
    application,
    capsys,
    path,
    status_code,
    expected_level,
    expected_path,
):
    @application.get("/unavailable")
    async def unavailable():
        return JSONResponse(
            status_code=503,
            content={"detail": "Service unavailable"},
        )

    with TestClient(application) as client:
        capsys.readouterr()

        response = client.get(path)

        records = read_http_logs(capsys)

    assert response.status_code == status_code
    assert len(records) == 1

    record = records[0]

    assert record["level"] == expected_level
    assert record["status_code"] == status_code
    assert record["path"] == expected_path
    assert record["request_id"] == response.headers["X-Request-ID"]


def test_http_logging_excludes_sensitive_request_data(
    application,
    capsys,
):
    @application.get("/items/{item_id}")
    async def get_item(item_id: str):
        return {"item_id": item_id}

    with TestClient(application) as client:
        capsys.readouterr()

        response = client.get(
            "/items/private-item-123?token=secret-query-token",
            headers={
                "Authorization": "Bearer secret-auth-token",
                "Cookie": "session=secret-session",
            },
        )

        records = read_http_logs(capsys)

    assert response.status_code == 200
    assert len(records) == 1

    record = records[0]
    serialized_record = json.dumps(record)

    assert record["path"] == "/items/{item_id}"
    assert "private-item-123" not in serialized_record
    assert "secret-query-token" not in serialized_record
    assert "secret-auth-token" not in serialized_record
    assert "secret-session" not in serialized_record


def test_http_logging_measures_request_duration(
    application,
    capsys,
):
    @application.get("/slow-request")
    async def slow_request():
        await asyncio.sleep(0.02)
        return {"status": "completed"}

    with TestClient(application) as client:
        capsys.readouterr()

        response = client.get("/slow-request")

        records = read_http_logs(capsys)

    assert response.status_code == 200
    assert len(records) == 1

    duration_ms = records[0]["duration_ms"]

    assert math.isfinite(duration_ms)
    assert duration_ms >= 15


def test_unhandled_exception_returns_safe_correlated_response(
    application,
):
    @application.get("/failing-request")
    async def failing_request():
        raise RuntimeError("Sensitive database connection information")

    with TestClient(
        application,
        raise_server_exceptions=False,
    ) as client:
        response = client.get("/failing-request")

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Internal server error",
    }

    assert "X-Request-ID" in response.headers
    assert response.headers["X-Request-ID"]

    assert "Sensitive database" not in response.text


def test_unhandled_exception_produces_correlated_failure_log(
    application,
    capsys,
):
    @application.get("/failing-request")
    async def failing_request():
        await asyncio.sleep(0.02)
        raise RuntimeError("password=secret-database-password")

    with TestClient(
        application,
        raise_server_exceptions=False,
    ) as client:
        capsys.readouterr()

        response = client.get("/failing-request")

        records = read_http_logs(capsys)

    assert response.status_code == 500
    assert len(records) == 1

    record = records[0]

    assert record["level"] == "ERROR"
    assert record["event"] == "http_request_failed"
    assert record["message"] == "HTTP request failed"
    assert record["service"] == "opspilot-api"
    assert record["method"] == "GET"
    assert record["path"] == "/failing-request"
    assert record["status_code"] == 500
    assert record["error_type"] == "RuntimeError"
    assert record["request_id"] == response.headers["X-Request-ID"]

    assert isinstance(record["duration_ms"], (int, float))
    assert math.isfinite(record["duration_ms"])
    assert record["duration_ms"] >= 15

    serialized_record = json.dumps(record)

    assert "secret-database-password" not in serialized_record
    assert "Traceback" not in serialized_record


def test_exception_after_response_start_is_logged_and_propagated(
    application,
    capsys,
):
    observed_request_ids = []

    async def failing_background_task():
        raise RuntimeError("Background task failed")

    @application.get("/background-failure")
    async def background_failure(request: Request):
        observed_request_ids.append(request.state.request_id)

        return JSONResponse(
            status_code=200,
            content={"status": "accepted"},
            background=BackgroundTask(failing_background_task),
        )

    with TestClient(application) as client:
        capsys.readouterr()

        with pytest.raises(
            RuntimeError,
            match="Background task failed",
        ):
            client.get("/background-failure")

        records = read_http_logs(capsys)

    assert len(records) == 1

    record = records[0]

    assert record["level"] == "ERROR"
    assert record["event"] == "http_request_failed"
    assert record["method"] == "GET"
    assert record["path"] == "/background-failure"
    assert record["status_code"] == 200
    assert record["error_type"] == "RuntimeError"
    assert record["request_id"] == observed_request_ids[0]

    assert math.isfinite(record["duration_ms"])
    assert record["duration_ms"] >= 0
