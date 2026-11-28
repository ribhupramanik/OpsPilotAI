import json
import logging


def test_json_formatter_produces_structured_log():
    from app.core.logging import JsonFormatter

    formatter = JsonFormatter()

    record = logging.LogRecord(
        name="opspilot.test",
        level=logging.INFO,
        pathname="test_logging.py",
        lineno=10,
        msg="Application started",
        args=(),
        exc_info=None,
    )

    record.created = 0.0

    result = json.loads(formatter.format(record))

    assert result["timestamp"] == "1970-01-01T00:00:00Z"
    assert result["level"] == "INFO"
    assert result["service"] == "opspilot-api"
    assert result["logger"] == "opspilot.test"
    assert result["message"] == "Application started"


def test_json_formatter_formats_message_arguments():
    from app.core.logging import JsonFormatter

    formatter = JsonFormatter()

    record = logging.LogRecord(
        name="opspilot.database",
        level=logging.ERROR,
        pathname="test_logging.py",
        lineno=20,
        msg="Connection failed for %s",
        args=("postgres",),
        exc_info=None,
    )

    result = json.loads(formatter.format(record))

    assert result["level"] == "ERROR"
    assert result["message"] == "Connection failed for postgres"


def test_json_formatter_includes_supported_context_fields():
    from app.core.logging import JsonFormatter

    formatter = JsonFormatter()

    record = logging.LogRecord(
        name="opspilot.api",
        level=logging.INFO,
        pathname="test_logging.py",
        lineno=30,
        msg="Request completed",
        args=(),
        exc_info=None,
    )

    record.event = "http_request_completed"
    record.request_id = "req-123"
    record.method = "GET"
    record.path = "/health"
    record.status_code = 200
    record.duration_ms = 12.5

    result = json.loads(formatter.format(record))

    assert result["event"] == "http_request_completed"
    assert result["request_id"] == "req-123"
    assert result["method"] == "GET"
    assert result["path"] == "/health"
    assert result["status_code"] == 200
    assert result["duration_ms"] == 12.5


def test_json_formatter_excludes_unapproved_context_fields():
    from app.core.logging import JsonFormatter

    formatter = JsonFormatter()

    record = logging.LogRecord(
        name="opspilot.security",
        level=logging.INFO,
        pathname="test_logging.py",
        lineno=40,
        msg="Request received",
        args=(),
        exc_info=None,
    )

    record.request_id = "req-456"
    record.password = "secret-password"
    record.api_key = "secret-api-key"
    record.authorization = "Bearer secret-token"

    formatted_log = formatter.format(record)
    result = json.loads(formatted_log)

    assert result["request_id"] == "req-456"
    assert "password" not in result
    assert "api_key" not in result
    assert "authorization" not in result
    assert "secret-password" not in formatted_log
    assert "secret-api-key" not in formatted_log
    assert "secret-token" not in formatted_log
