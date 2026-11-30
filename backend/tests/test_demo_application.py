import pytest
from fastapi.testclient import TestClient

from app.demo.main import create_demo_app


@pytest.fixture
def client():
    with TestClient(create_demo_app()) as test_client:
        yield test_client


def test_demo_health(client):
    response = client.get("/health")

    assert response.status_code == 200

    assert response.json() == {
        "service": "demo-api",
        "status": "healthy",
    }


@pytest.mark.parametrize(
    ("order_id", "status", "total_paise"),
    [
        (1001, "confirmed", 149900),
        (1002, "shipped", 249900),
    ],
)
def test_demo_order_retrieval(
    client,
    order_id,
    status,
    total_paise,
):
    response = client.get(f"/orders/{order_id}")

    assert response.status_code == 200

    assert response.json() == {
        "order_id": order_id,
        "status": status,
        "total_paise": total_paise,
        "currency": "INR",
    }


def test_demo_order_not_found(client):
    response = client.get("/orders/9999")

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Order not found",
    }


@pytest.mark.parametrize("order_id", ["invalid", "0"])
def test_demo_rejects_invalid_order_id(client, order_id):
    response = client.get(f"/orders/{order_id}")

    assert response.status_code == 422
