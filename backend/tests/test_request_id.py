from uuid import UUID

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def application():
    settings = Settings(
        environment="testing",
        debug=False,
        _env_file=None,
    )

    return create_app(settings)


def test_request_id_header_contains_valid_uuid(application):
    client = TestClient(application)

    response = client.get("/health")

    assert response.status_code == 200
    assert "X-Request-ID" in response.headers

    request_id = response.headers["X-Request-ID"]
    parsed_id = UUID(request_id)

    assert parsed_id.version == 4
    assert str(parsed_id) == request_id


def test_each_request_receives_unique_request_id(application):
    client = TestClient(application)

    first_response = client.get("/health")
    second_response = client.get("/health")

    first_request_id = first_response.headers["X-Request-ID"]
    second_request_id = second_response.headers["X-Request-ID"]

    assert first_request_id != second_request_id


def test_request_id_is_available_in_request_state(application):
    @application.get("/test-request-id")
    async def read_request_id(request: Request):
        return {
            "request_id": getattr(request.state, "request_id", None),
        }

    client = TestClient(application)

    response = client.get("/test-request-id")

    assert response.status_code == 200
    assert response.json()["request_id"] is not None
    assert response.json()["request_id"] == response.headers["X-Request-ID"]


def test_request_id_does_not_trust_client_supplied_id(application):
    client = TestClient(application)

    supplied_id = "550e8400-e29b-41d4-a716-446655440000"

    response = client.get(
        "/health",
        headers={"X-Request-ID": supplied_id},
    )

    assert response.status_code == 200

    generated_id = response.headers["X-Request-ID"]

    assert generated_id != supplied_id
    assert UUID(generated_id).version == 4
