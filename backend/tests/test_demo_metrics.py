from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from app.demo.main import create_demo_app

TOKEN = "test-metrics-fault-token"

HEADERS = {
    "X-Demo-Fault-Token": TOKEN,
}

REQUEST_METRIC = "opspilot_demo_http_requests_total"
DURATION_METRIC = "opspilot_demo_http_request_duration_seconds"

ORDER_LABELS = {
    "method": "GET",
    "route": "/orders/{order_id}",
}


@pytest.fixture
def client():
    with TestClient(create_demo_app(fault_token=TOKEN)) as test_client:
        yield test_client


def read_samples(client):
    response = client.get("/metrics")

    assert response.status_code == 200

    return [
        sample
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    ]


def metric_value(client, name, labels):
    for sample in read_samples(client):
        if sample.name == name and sample.labels == labels:
            return sample.value

    return None


def request_count(client, status):
    return metric_value(
        client,
        REQUEST_METRIC,
        {
            **ORDER_LABELS,
            "status": str(status),
        },
    )


def set_mode(client, mode):
    response = client.post(
        "/internal/faults",
        json={"mode": mode},
        headers=HEADERS,
    )

    assert response.status_code == 200


def test_metrics_endpoint_exposes_prometheus_format(client):
    response = client.get("/metrics")

    assert response.status_code == 200

    assert response.headers["content-type"].startswith("text/plain")

    assert "# TYPE opspilot_demo_http_requests_total counter" in response.text

    assert (
        "# TYPE opspilot_demo_http_request_duration_seconds histogram"
    ) in response.text


def test_metrics_record_order_responses(client):
    assert client.get("/orders/1001").status_code == 200
    assert client.get("/orders/1002").status_code == 200
    assert client.get("/orders/9999").status_code == 404
    assert client.get("/orders/invalid").status_code == 422

    assert request_count(client, 200) == 2
    assert request_count(client, 404) == 1
    assert request_count(client, 422) == 1

    assert (
        metric_value(
            client,
            f"{DURATION_METRIC}_count",
            ORDER_LABELS,
        )
        == 4
    )


def test_metrics_record_faults_and_recovery(client):
    set_mode(client, "error_rate")

    for _ in range(6):
        client.get("/orders/1001")

    assert request_count(client, 200) == 3
    assert request_count(client, 500) == 3

    set_mode(client, "dependency_failure")

    for _ in range(2):
        client.get("/orders/1002")

    assert request_count(client, 503) == 2

    set_mode(client, "normal")

    assert client.get("/orders/1001").status_code == 200

    assert request_count(client, 200) == 4
    assert request_count(client, 500) == 3
    assert request_count(client, 503) == 2


def test_metrics_record_response_latency(
    client,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.demo.metrics.perf_counter",
        MagicMock(side_effect=[10.0, 11.0]),
    )

    monkeypatch.setattr(
        "app.demo.main.sleep",
        MagicMock(),
    )

    set_mode(client, "high_latency")

    assert client.get("/orders/1001").status_code == 200

    assert (
        metric_value(
            client,
            f"{DURATION_METRIC}_count",
            ORDER_LABELS,
        )
        == 1
    )

    assert (
        metric_value(
            client,
            f"{DURATION_METRIC}_sum",
            ORDER_LABELS,
        )
        == 1.0
    )

    assert (
        metric_value(
            client,
            f"{DURATION_METRIC}_bucket",
            {
                **ORDER_LABELS,
                "le": "0.5",
            },
        )
        == 0
    )

    assert (
        metric_value(
            client,
            f"{DURATION_METRIC}_bucket",
            {
                **ORDER_LABELS,
                "le": "1.5",
            },
        )
        == 1
    )


def test_metrics_exclude_non_workload_endpoints(client):
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/unknown").status_code == 404

    set_mode(client, "normal")

    assert client.get("/orders/1001").status_code == 200

    samples = [
        sample for sample in read_samples(client) if sample.name == REQUEST_METRIC
    ]

    assert len(samples) == 1
    assert samples[0].labels == {
        **ORDER_LABELS,
        "status": "200",
    }
    assert samples[0].value == 1


def test_metrics_are_isolated_between_applications(client):
    assert client.get("/orders/1001").status_code == 200

    with TestClient(create_demo_app()) as other_client:
        assert request_count(other_client, 200) is None

        assert other_client.get("/orders/1001").status_code == 200

        assert request_count(other_client, 200) == 1

    assert request_count(client, 200) == 1


def test_metrics_record_unexpected_server_failure(monkeypatch):
    monkeypatch.setattr(
        "app.demo.main.FaultController.next_mode",
        MagicMock(side_effect=RuntimeError("Unexpected failure")),
    )

    with TestClient(
        create_demo_app(),
        raise_server_exceptions=False,
    ) as client:
        assert client.get("/orders/1001").status_code == 500

        assert request_count(client, 500) == 1

        assert (
            metric_value(
                client,
                f"{DURATION_METRIC}_count",
                ORDER_LABELS,
            )
            == 1
        )
