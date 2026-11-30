from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.demo.main import create_demo_app

TOKEN = "test-fault-control-token"

HEADERS = {
    "X-Demo-Fault-Token": TOKEN,
}


@pytest.fixture
def client():
    application = create_demo_app(fault_token=TOKEN)

    with TestClient(application) as test_client:
        yield test_client


def set_mode(client, mode):
    response = client.post(
        "/internal/faults",
        json={"mode": mode},
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.json() == {"mode": mode}


def test_fault_control_disabled_by_default():
    with TestClient(create_demo_app()) as client:
        response = client.post(
            "/internal/faults",
            json={"mode": "error_rate"},
            headers=HEADERS,
        )

        assert response.status_code == 404
        assert client.get("/orders/1001").status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Demo-Fault-Token": "incorrect-token"},
    ],
)
def test_fault_control_requires_valid_token(client, headers):
    response = client.post(
        "/internal/faults",
        json={"mode": "error_rate"},
        headers=headers,
    )

    assert response.status_code == 403

    for _ in range(4):
        assert client.get("/orders/1001").status_code == 200


def test_fault_control_rejects_invalid_mode(client):
    response = client.post(
        "/internal/faults",
        json={"mode": "invalid"},
        headers=HEADERS,
    )

    assert response.status_code == 422
    assert client.get("/orders/1001").status_code == 200


def test_controlled_error_rate_and_recovery(client):
    set_mode(client, "error_rate")

    responses = [client.get("/orders/1001") for _ in range(6)]

    assert [response.status_code for response in responses] == [
        200,
        500,
        200,
        500,
        200,
        500,
    ]

    assert responses[1].json() == {
        "detail": "Internal server error",
    }

    assert client.get("/health").status_code == 200

    set_mode(client, "normal")

    for _ in range(4):
        assert client.get("/orders/1001").status_code == 200

    set_mode(client, "error_rate")

    assert client.get("/orders/1001").status_code == 200
    assert client.get("/orders/1001").status_code == 500


def test_controlled_high_latency(client, monkeypatch):
    sleep = MagicMock()

    monkeypatch.setattr(
        "app.demo.main.sleep",
        sleep,
    )

    set_mode(client, "high_latency")

    response = client.get("/orders/1001")

    assert response.status_code == 200
    sleep.assert_called_once_with(1.0)

    set_mode(client, "normal")

    assert client.get("/orders/1001").status_code == 200

    sleep.assert_called_once_with(1.0)


def test_dependency_failure_and_recovery(client):
    set_mode(client, "dependency_failure")

    response = client.get("/orders/1001")

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Service temporarily unavailable",
    }

    assert client.get("/health").status_code == 200
    assert client.get("/orders/9999").status_code == 404
    assert client.get("/orders/invalid").status_code == 422

    set_mode(client, "normal")

    assert client.get("/orders/1001").status_code == 200


def test_fault_state_is_isolated_between_applications(client):
    set_mode(client, "dependency_failure")

    with TestClient(create_demo_app()) as other_client:
        assert other_client.get("/orders/1001").status_code == 200

    assert client.get("/orders/1001").status_code == 503
