import json
import logging

import pytest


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


@pytest.fixture
def isolated_opspilot_logger():
    logger = logging.getLogger("opspilot")

    original_handlers = logger.handlers[:]
    original_level = logger.level
    original_propagate = logger.propagate

    logger.handlers = []

    try:
        yield logger
    finally:
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()

        logger.handlers = original_handlers
        logger.setLevel(original_level)
        logger.propagate = original_propagate


def test_configure_logging_sets_requested_level(
    isolated_opspilot_logger,
):
    from app.core.logging import configure_logging

    configure_logging("WARNING")

    assert isolated_opspilot_logger.level == logging.WARNING
    assert isolated_opspilot_logger.propagate is False


def test_configure_logging_outputs_structured_json(
    isolated_opspilot_logger,
    capsys,
):
    from app.core.logging import configure_logging

    configure_logging("INFO")

    logger = logging.getLogger("opspilot.demo")
    logger.info("Application started")

    captured = capsys.readouterr()
    result = json.loads(captured.out)

    assert result["level"] == "INFO"
    assert result["service"] == "opspilot-api"
    assert result["logger"] == "opspilot.demo"
    assert result["message"] == "Application started"


def test_configure_logging_filters_lower_priority_messages(
    isolated_opspilot_logger,
    capsys,
):
    from app.core.logging import configure_logging

    configure_logging("WARNING")

    logger = logging.getLogger("opspilot.demo")

    logger.debug("Debug message")
    logger.info("Info message")
    logger.warning("Warning message")
    logger.error("Error message")

    captured = capsys.readouterr()

    records = [json.loads(line) for line in captured.out.splitlines()]

    assert len(records) == 2
    assert [record["level"] for record in records] == [
        "WARNING",
        "ERROR",
    ]


def test_configure_logging_does_not_duplicate_handlers(
    isolated_opspilot_logger,
    capsys,
):
    from app.core.logging import configure_logging

    configure_logging("INFO")
    configure_logging("DEBUG")
    configure_logging("DEBUG")

    assert len(isolated_opspilot_logger.handlers) == 1
    assert isolated_opspilot_logger.level == logging.DEBUG

    logger = logging.getLogger("opspilot.demo")
    logger.info("Single log message")

    captured = capsys.readouterr()
    records = captured.out.splitlines()

    assert len(records) == 1
    assert json.loads(records[0])["message"] == "Single log message"
