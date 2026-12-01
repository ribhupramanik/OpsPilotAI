import json
import logging
from io import StringIO
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter
from app.demo.main import create_demo_app


@pytest.mark.parametrize(
    ("mode", "expected_statuses"),
    [
        ("normal", [200, 200]),
        ("error_rate", [200, 500]),
        ("high_latency", [200]),
        ("dependency_failure", [503, 503]),
    ],
)
def test_demo_order_request_logging(
    mode,
    expected_statuses,
    caplog,
    monkeypatch,
):
    logger = logging.getLogger("opspilot.http")

    caplog.set_level(logging.INFO, logger="opspilot.http")

    monkeypatch.setattr(logger, "propagate", False)

    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())

    logger.addHandler(handler)

    try:
        with TestClient(create_demo_app(fault_token="test-fault-token")) as client:
            response = client.post(
                "/internal/faults",
                json={"mode": mode},
                headers={
                    "X-Demo-Fault-Token": "test-fault-token",
                },
            )

            assert response.status_code == 200

            stream.seek(0)
            stream.truncate(0)

            responses = [client.get("/orders/1001") for _ in expected_statuses]

            assert [response.status_code for response in responses] == expected_statuses

            records = [json.loads(line) for line in stream.getvalue().splitlines()]

            records = [
                record
                for record in records
                if record.get("path") == "/orders/{order_id}"
            ]

            assert len(records) == len(expected_statuses)

            request_ids = set()

            for response, record, status in zip(
                responses,
                records,
                expected_statuses,
                strict=True,
            ):
                request_id = response.headers["X-Request-ID"]

                UUID(request_id)

                request_ids.add(request_id)

                assert record["request_id"] == request_id
                assert record["method"] == "GET"
                assert record["status_code"] == status
                assert record["duration_ms"] >= 0

                assert record["event"] == "http_request_completed"

                assert record["timestamp"].endswith("Z")

                if status >= 500:
                    assert record["level"] == "ERROR"
                else:
                    assert record["level"] == "INFO"

                if mode == "high_latency":
                    assert record["duration_ms"] >= 900

            assert len(request_ids) == len(responses)

    finally:
        logger.removeHandler(handler)
        handler.close()
        stream.close()
