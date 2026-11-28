from fastapi.testclient import TestClient

from app.main import create_app


def test_ci_rejects_health_regression():
    with TestClient(create_app()) as client:
        response = client.get("/health")

    assert response.status_code == 503
