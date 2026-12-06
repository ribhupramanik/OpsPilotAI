from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes.execution import get_execution_service
from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app
from app.remediation.execution_repository import ExecutionConflictError
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.execution_schemas import ExecutionRequest
from app.remediation.execution_service import ExecutionService

OPERATOR_TOKEN = "a" * 64
OPERATOR_ID = "execution-test-operator"
FINGERPRINT = "b" * 64


@pytest.fixture
def execution_service():
    return Mock(spec=ExecutionService)


@pytest.fixture
def service_dependency(execution_service):
    return Mock(return_value=execution_service)


@pytest.fixture
def application(service_dependency):
    application = create_app(
        settings=Settings(
            database_enabled=False,
            redis_enabled=False,
            _env_file=None,
        ),
    )

    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=OPERATOR_TOKEN,
        reviewer_id=OPERATOR_ID,
        _env_file=None,
    )

    application.dependency_overrides[get_execution_service] = lambda: (
        service_dependency()
    )

    return application


@pytest.fixture
def client(application):
    with TestClient(application) as client:
        yield client


@pytest.fixture
def attempt_id():
    return uuid4()


@pytest.fixture
def authorization_headers():
    return {
        "Authorization": f"Bearer {OPERATOR_TOKEN}",
    }


def execution_url(attempt_id):
    return f"/remediation-attempts/{attempt_id}/executions"


def test_create_execution_returns_created_response(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_id = uuid4()

    execution_service.run.return_value = execution_id

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 201

    assert response.json() == {
        "execution_id": str(execution_id),
    }

    assert response.headers["Location"] == (f"/executions/{execution_id}")

    assert response.headers["Cache-Control"] == "no-store"

    execution_service.run.assert_called_once_with(
        attempt_id=attempt_id,
        request=ExecutionRequest(
            review_fingerprint=FINGERPRINT,
        ),
        operator_id=OPERATOR_ID,
    )


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer invalid-token"},
        {"Authorization": "Basic invalid-token"},
    ],
)
def test_create_execution_requires_operator_authentication(
    client,
    execution_service,
    service_dependency,
    attempt_id,
    headers,
):
    response = client.post(
        execution_url(attempt_id),
        headers=headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 401

    assert response.json() == {
        "detail": "Invalid operator credentials",
    }

    assert response.headers["WWW-Authenticate"] == "Bearer"

    service_dependency.assert_not_called()

    execution_service.run.assert_not_called()


def test_create_execution_rejects_unconfigured_operator(
    application,
    execution_service,
    service_dependency,
    attempt_id,
    authorization_headers,
):
    application.dependency_overrides[get_operator_settings] = lambda: OperatorSettings(
        token=None,
        reviewer_id=None,
        _env_file=None,
    )

    with TestClient(application) as client:
        response = client.post(
            execution_url(attempt_id),
            headers=authorization_headers,
            json={
                "review_fingerprint": FINGERPRINT,
            },
        )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Operator authentication unavailable",
    }

    service_dependency.assert_not_called()

    execution_service.run.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"review_fingerprint": ""},
        {"review_fingerprint": "a" * 63},
        {"review_fingerprint": "a" * 65},
        {"review_fingerprint": "z" * 64},
        {"review_fingerprint": None},
        {
            "review_fingerprint": FINGERPRINT,
            "operator_id": "unauthorized-operator",
        },
        {
            "review_fingerprint": FINGERPRINT,
            "skip_approval": True,
        },
    ],
)
def test_create_execution_rejects_invalid_payload(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
    payload,
):
    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json=payload,
    )

    assert response.status_code == 422

    execution_service.run.assert_not_called()


def test_create_execution_rejects_invalid_attempt_identity(
    client,
    execution_service,
    authorization_headers,
):
    response = client.post(
        execution_url("invalid-uuid"),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 422

    execution_service.run.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        LookupError("Remediation attempt not found"),
        LookupError("Investigation not found"),
        LookupError("Incident not found"),
    ],
)
def test_create_execution_handles_missing_authorization_records(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
    error,
):
    execution_service.run.side_effect = error

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Execution authorization records not found",
    }

    execution_service.run.assert_called_once()


def test_create_execution_handles_duplicate_execution(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_service.run.side_effect = ExecutionConflictError(
        "Synthetic execution conflict",
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Remediation execution conflict",
    }

    execution_service.run.assert_called_once()


@pytest.mark.parametrize(
    "error_code",
    [
        "approval_required",
        "approval_not_granted",
        "approval_fingerprint_mismatch",
        "review_fingerprint_mismatch",
        "incident_not_active",
        "attempt_not_eligible",
        "policy_rejected",
    ],
)
def test_create_execution_handles_safety_rejection(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
    error_code,
):
    execution_service.run.side_effect = ExecutionSafetyError(
        error_code,
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 409

    assert response.json() == {
        "detail": "Remediation execution rejected",
    }

    execution_service.run.assert_called_once()


def test_create_execution_handles_database_failure(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_service.run.side_effect = SQLAlchemyError(
        "Sensitive synthetic database failure",
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Execution data unavailable",
    }

    assert "Sensitive synthetic" not in response.text

    execution_service.run.assert_called_once()


def test_create_execution_handles_internal_validation_failure(
    client,
    execution_service,
    attempt_id,
    authorization_headers,
):
    execution_service.run.side_effect = ValueError(
        "Sensitive internal execution failure",
    )

    response = client.post(
        execution_url(attempt_id),
        headers=authorization_headers,
        json={
            "review_fingerprint": FINGERPRINT,
        },
    )

    assert response.status_code == 500

    assert response.json() == {
        "detail": "Execution processing failed",
    }

    assert "Sensitive internal" not in response.text

    execution_service.run.assert_called_once()
