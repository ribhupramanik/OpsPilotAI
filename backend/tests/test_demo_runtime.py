import json
import logging
from logging.handlers import RotatingFileHandler

import pytest
from fastapi.testclient import TestClient

from app.core.logging import configure_logging
from app.demo.runtime import create_runtime_app


@pytest.fixture(autouse=True)
def isolate_logging():
    logger = logging.getLogger("opspilot")

    previous_handlers = logger.handlers[:]
    previous_level = logger.level
    previous_propagation = logger.propagate

    for handler in previous_handlers:
        logger.removeHandler(handler)

    try:
        yield

    finally:
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()

        for handler in previous_handlers:
            logger.addHandler(handler)

        logger.setLevel(previous_level)
        logger.propagate = previous_propagation


@pytest.mark.parametrize("file_output", [False, True])
def test_demo_runtime_logging(
    file_output,
    tmp_path,
    monkeypatch,
    capsys,
):
    log_file = tmp_path / "demo-api.jsonl"

    monkeypatch.setenv(
        "OPSPILOT_LOG_LEVEL",
        "INFO",
    )

    monkeypatch.setenv(
        "OPSPILOT_DEMO_FAULT_TOKEN",
        "test-fault-token",
    )

    if file_output:
        monkeypatch.setenv(
            "OPSPILOT_DEMO_LOG_FILE",
            str(log_file),
        )
    else:
        monkeypatch.delenv(
            "OPSPILOT_DEMO_LOG_FILE",
            raising=False,
        )

    with TestClient(create_runtime_app()) as client:
        normal_response = client.get("/orders/1001")

        assert normal_response.status_code == 200

        response = client.post(
            "/internal/faults",
            json={"mode": "dependency_failure"},
            headers={
                "X-Demo-Fault-Token": "test-fault-token",
            },
        )

        assert response.status_code == 200

        failure_response = client.get("/orders/1001")

        assert failure_response.status_code == 503

    output = capsys.readouterr().out

    records = [json.loads(line) for line in output.splitlines()]

    order_records = [
        record for record in records if record.get("path") == "/orders/{order_id}"
    ]

    assert len(order_records) == 2

    assert [record["status_code"] for record in order_records] == [200, 503]

    assert [record["level"] for record in order_records] == ["INFO", "ERROR"]

    assert all(record["service"] == "demo-api" for record in records)

    assert order_records[0]["request_id"] == (normal_response.headers["X-Request-ID"])

    assert order_records[1]["request_id"] == (failure_response.headers["X-Request-ID"])

    assert "test-fault-token" not in output

    if file_output:
        assert log_file.is_file()

        assert log_file.read_text(encoding="utf-8") == output
    else:
        assert not log_file.exists()


def test_configured_log_file_rotates(tmp_path):
    log_file = tmp_path / "demo-api.jsonl"

    configure_logging(
        service_name="demo-api",
        log_file=str(log_file),
    )

    logger = logging.getLogger("opspilot")

    handler = next(
        handler
        for handler in logger.handlers
        if isinstance(handler, RotatingFileHandler)
    )

    assert handler.maxBytes == 5 * 1024 * 1024
    assert handler.backupCount == 3

    logger.info("Before rotation")

    handler.maxBytes = 1

    logger.info("After rotation")

    backup = log_file.with_name("demo-api.jsonl.1")

    assert backup.is_file()

    previous_record = json.loads(backup.read_text(encoding="utf-8"))

    current_record = json.loads(log_file.read_text(encoding="utf-8"))

    assert previous_record["message"] == "Before rotation"
    assert current_record["message"] == "After rotation"

    assert previous_record["service"] == "demo-api"
    assert current_record["service"] == "demo-api"
