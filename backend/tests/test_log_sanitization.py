import json
import logging

import pytest

from app.core.logging import JsonFormatter


def format_log(message, args=(), extra=None):
    record = logging.LogRecord(
        name="opspilot.test",
        level=logging.ERROR,
        pathname="test_log_sanitization.py",
        lineno=1,
        msg=message,
        args=args,
        exc_info=None,
    )

    if extra is not None:
        for key, value in extra.items():
            setattr(record, key, value)

    return json.loads(JsonFormatter().format(record))


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Connection failed: password=secret-password",
            "Connection failed: password=[REDACTED]",
        ),
        (
            'Configuration contains "api_key": "secret-api-key"',
            'Configuration contains "api_key": "[REDACTED]"',
        ),
        (
            "Authorization: Bearer secret-access-token",
            "Authorization: Bearer [REDACTED]",
        ),
        (
            "Authorization: Basic secret-basic-credential",
            "Authorization: Basic [REDACTED]",
        ),
        (
            "Request failed: /callback?token=secret-token&status=failed",
            "Request failed: /callback?token=[REDACTED]&status=failed",
        ),
        (
            "Connection: postgresql://admin:secret-db-password@localhost/db",
            "Connection: postgresql://[REDACTED]@localhost/db",
        ),
    ],
)
def test_formatter_redacts_sensitive_message_content(
    message,
    expected,
):
    result = format_log(message)

    assert result["message"] == expected


def test_formatter_redacts_sensitive_formatted_arguments():
    result = format_log(
        "Authentication failed: PASSWORD=%s",
        args=("secret-formatted-password",),
    )

    assert result["message"] == ("Authentication failed: PASSWORD=[REDACTED]")


def test_formatter_sanitizes_approved_string_context_fields():
    result = format_log(
        "Request failed",
        extra={
            "event": "authentication_failed token=secret-event-token",
            "path": "/callback?token=secret-path-token",
            "status_code": 401,
        },
    )

    assert result["event"] == ("authentication_failed token=[REDACTED]")
    assert result["path"] == "/callback?token=[REDACTED]"
    assert result["status_code"] == 401

    serialized = json.dumps(result)

    assert "secret-event-token" not in serialized
    assert "secret-path-token" not in serialized


def test_formatter_excludes_invalid_context_field_types():
    result = format_log(
        "Request failed",
        extra={
            "event": {"password": "secret-nested-password"},
            "path": ["secret-path-value"],
            "status_code": "secret-status-value",
            "duration_ms": {"token": "secret-duration-token"},
            "method": "GET",
        },
    )

    assert "event" not in result
    assert "path" not in result
    assert "status_code" not in result
    assert "duration_ms" not in result
    assert result["method"] == "GET"

    serialized = json.dumps(result)

    assert "secret-" not in serialized


def test_formatter_preserves_non_sensitive_operational_data():
    result = format_log(
        "Database connection failed after 3 attempts",
        extra={
            "event": "database_connection_failed",
            "request_id": "req-demo-001",
            "method": "GET",
            "path": "/incidents/{incident_id}",
            "status_code": 503,
            "duration_ms": 125.75,
            "error_type": "ConnectionError",
        },
    )

    assert result["message"] == ("Database connection failed after 3 attempts")
    assert result["event"] == "database_connection_failed"
    assert result["request_id"] == "req-demo-001"
    assert result["method"] == "GET"
    assert result["path"] == "/incidents/{incident_id}"
    assert result["status_code"] == 503
    assert result["duration_ms"] == 125.75
    assert result["error_type"] == "ConnectionError"


@pytest.mark.parametrize(
    "duration",
    [
        True,
        float("nan"),
        float("inf"),
        float("-inf"),
    ],
)
def test_formatter_excludes_invalid_numeric_values(duration):
    result = format_log(
        "Request completed",
        extra={
            "status_code": True,
            "duration_ms": duration,
        },
    )

    assert "status_code" not in result
    assert "duration_ms" not in result
