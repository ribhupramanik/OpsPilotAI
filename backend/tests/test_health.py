from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint_returns_healthy_status():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "opspilot-api",
    }


def test_health_endpoint_defines_response_schema():
    response = client.get("/openapi.json")

    assert response.status_code == 200

    specification = response.json()

    response_schema = specification["paths"]["/health"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]

    assert response_schema["$ref"] == "#/components/schemas/HealthResponse"

    schema = specification["components"]["schemas"]["HealthResponse"]

    assert set(schema["properties"]) == {"status", "service"}
    assert set(schema["required"]) == {"status", "service"}
    assert schema["properties"]["status"]["type"] == "string"
    assert schema["properties"]["service"]["type"] == "string"
