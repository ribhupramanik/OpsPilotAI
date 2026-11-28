import asyncio
import json
import math

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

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
