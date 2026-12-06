from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_database_session
from app.api.routes.execution import get_execution_service
from app.core.config import Settings
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.main import create_app
from app.models import (
    RemediationExecution,
    RemediationRecoveryAttempt,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.execution_service import ExecutionService
from app.schemas.execution import (
    ExecutionResponse,
    RecoveryAttemptResponse,
)

OPERATOR_TOKEN = "a" * 64
OPERATOR_ID = "execution-lifecycle-operator"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


@pytest.fixture
def execution_record():
    return RemediationExecution(
        id=uuid4(),
        remediation_attempt_id=uuid4(),
        approval_id=uuid4(),
        operator_id=OPERATOR_ID,
        review_fingerprint="b" * 64,
        fingerprint_version=1,
        status="pending_recovery",
        plan_snapshot={
            "summary": "Recover the sandbox service",
            "actions": [],
            "limitations": [],
        },
        changes_state=True,
        requires_approval=True,
        action_results=[
            {
                "action": "reset_demo_fault",
                "status": "succeeded",
            },
        ],
        verification_result=None,
        error_code=None,
        created_at=NOW,
        started_at=NOW + timedelta(seconds=1),
        acknowledgement_received_at=(NOW + timedelta(seconds=2)),
        finished_at=None,
    )


@pytest.fixture
def recovery_records(execution_record):
    return [
        RemediationRecoveryAttempt(
            execution_id=execution_record.id,
            attempt_number=1,
            claim_token=uuid4(),
            status="retry",
            started_at=NOW + timedelta(seconds=80),
            lease_expires_at=NOW + timedelta(seconds=140),
            finished_at=NOW + timedelta(seconds=85),
            error_code="recovery_evidence_expired",
        ),
        RemediationRecoveryAttempt(
            execution_id=execution_record.id,
            attempt_number=2,
            claim_token=uuid4(),
            status="running",
            started_at=NOW + timedelta(seconds=115),
            lease_expires_at=NOW + timedelta(seconds=175),
            finished_at=None,
            error_code=None,
        ),
    ]


@pytest.fixture
def session(execution_record, recovery_records):
    session = Mock(spec=Session)

    session.get.return_value = execution_record
    session.scalar.return_value = execution_record
    session.scalars.return_value.all.return_value = recovery_records

    return session


@pytest.fixture
def execution_service():
    return Mock(spec=ExecutionService)


@pytest.fixture
def session_dependency(session):
    return Mock(return_value=session)


@pytest.fixture
def service_dependency(execution_service):
    return Mock(return_value=execution_service)


@pytest.fixture
def application(
    session_dependency,
    service_dependency,
):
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

    application.dependency_overrides[get_database_session] = lambda: (
        session_dependency()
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
def headers():
    return {
        "Authorization": f"Bearer {OPERATOR_TOKEN}",
    }


@pytest.fixture
def urls(execution_record):
    return {
        "execution": (f"/executions/{execution_record.id}"),
        "attempt": (
            f"/remediation-attempts/{execution_record.remediation_attempt_id}/execution"
        ),
        "history": (f"/executions/{execution_record.id}/recovery-attempts"),
        "reconcile": (f"/executions/{execution_record.id}/recovery/reconcile"),
    }


def assert_read_only(session):
    session.add.assert_not_called()
    session.delete.assert_not_called()
    session.flush.assert_not_called()
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["execution", "attempt"],
)
def test_retrieve_execution(
    client,
    execution_record,
    execution_service,
    service_dependency,
    session,
    headers,
    urls,
    endpoint,
):
    response = client.get(
        urls[endpoint],
        headers=headers,
    )

    assert response.status_code == 200

    expected = ExecutionResponse.model_validate(
        execution_record,
    ).model_dump(mode="json")

    assert response.json() == expected

    assert response.headers["Cache-Control"] == "no-store"

    assert "review_fingerprint" not in response.json()

    assert "fingerprint_version" not in response.json()

    assert_read_only(session)

    service_dependency.assert_not_called()

    execution_service.run.assert_not_called()

    execution_service.complete_recovery.assert_not_called()


def test_retrieve_execution_by_id_queries_correct_record(
    client,
    session,
    execution_record,
    headers,
    urls,
):
    response = client.get(
        urls["execution"],
        headers=headers,
    )

    assert response.status_code == 200

    session.get.assert_called_once_with(
        RemediationExecution,
        execution_record.id,
    )


def test_retrieve_recovery_history(
    client,
    session,
    recovery_records,
    service_dependency,
    headers,
    urls,
):
    response = client.get(
        urls["history"],
        headers=headers,
    )

    assert response.status_code == 200

    expected = [
        RecoveryAttemptResponse.model_validate(
            record,
        ).model_dump(mode="json")
        for record in recovery_records
    ]

    assert response.json() == expected

    assert [record["attempt_number"] for record in response.json()] == [1, 2]

    assert response.headers["Cache-Control"] == "no-store"

    for record in recovery_records:
        assert str(record.claim_token) not in response.text

    for record in response.json():
        assert "claim_token" not in record

    assert_read_only(session)

    service_dependency.assert_not_called()


def test_retrieve_empty_recovery_history(
    client,
    session,
    headers,
    urls,
):
    session.scalars.return_value.all.return_value = []

    response = client.get(
        urls["history"],
        headers=headers,
    )

    assert response.status_code == 200

    assert response.json() == []

    assert response.headers["Cache-Control"] == "no-store"

    assert_read_only(session)


@pytest.mark.parametrize(
    "endpoint",
    ["execution", "attempt", "history"],
)
def test_retrieve_missing_execution(
    client,
    session,
    headers,
    urls,
    endpoint,
):
    session.get.return_value = None
    session.scalar.return_value = None

    response = client.get(
        urls[endpoint],
        headers=headers,
    )

    assert response.status_code == 404

    assert response.json() == {
        "detail": "Execution not found",
    }

    session.scalars.assert_not_called()

    assert_read_only(session)


@pytest.mark.parametrize(
    "endpoint",
    ["execution", "attempt", "history"],
)
def test_execution_retrieval_handles_database_failure(
    client,
    session,
    headers,
    urls,
    endpoint,
):
    error = SQLAlchemyError(
        "Sensitive database failure",
    )

    if endpoint == "execution":
        session.get.side_effect = error

    elif endpoint == "attempt":
        session.scalar.side_effect = error

    else:
        session.scalars.side_effect = error

    response = client.get(
        urls[endpoint],
        headers=headers,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Execution data unavailable",
    }

    assert "Sensitive database" not in response.text

    assert_read_only(session)


@pytest.mark.parametrize(
    "endpoint",
    ["execution", "attempt", "history", "reconcile"],
)
@pytest.mark.parametrize(
    "authorization",
    [
        {},
        {"Authorization": "Bearer invalid-token"},
    ],
)
def test_lifecycle_endpoints_require_authentication(
    client,
    session_dependency,
    service_dependency,
    execution_service,
    urls,
    endpoint,
    authorization,
):
    method = "POST" if endpoint == "reconcile" else "GET"

    response = client.request(
        method,
        urls[endpoint],
        headers=authorization,
    )

    assert response.status_code == 401

    assert response.json() == {
        "detail": "Invalid operator credentials",
    }

    assert response.headers["WWW-Authenticate"] == "Bearer"

    session_dependency.assert_not_called()

    service_dependency.assert_not_called()

    execution_service.complete_recovery.assert_not_called()


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", "/executions/invalid-uuid"),
        (
            "GET",
            "/remediation-attempts/invalid-uuid/execution",
        ),
        (
            "GET",
            "/executions/invalid-uuid/recovery-attempts",
        ),
        (
            "POST",
            "/executions/invalid-uuid/recovery/reconcile",
        ),
    ],
)
def test_lifecycle_endpoints_reject_invalid_identifiers(
    client,
    session,
    execution_service,
    headers,
    method,
    url,
):
    response = client.request(
        method,
        url,
        headers=headers,
    )

    assert response.status_code == 422

    session.get.assert_not_called()
    session.scalar.assert_not_called()
    session.scalars.assert_not_called()

    execution_service.complete_recovery.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    ["execution", "attempt", "history"],
)
def test_execution_retrieval_requires_database(
    application,
    client,
    headers,
    urls,
    endpoint,
):
    del application.dependency_overrides[get_database_session]

    response = client.get(
        urls[endpoint],
        headers=headers,
    )

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Database is not configured",
    }


@pytest.mark.parametrize(
    "result",
    [
        "waiting_for_window",
        "waiting_for_retry",
        "in_progress",
        "interrupted",
        "retry",
        "succeeded",
        "indeterminate",
        "manual_review",
    ],
)
def test_reconcile_recovery_returns_service_outcome(
    client,
    execution_record,
    execution_service,
    session_dependency,
    headers,
    urls,
    result,
):
    execution_service.complete_recovery.return_value = result

    response = client.post(
        urls["reconcile"],
        headers=headers,
    )

    assert response.status_code == 200

    assert response.json() == {
        "execution_id": str(execution_record.id),
        "result": result,
    }

    assert response.headers["Cache-Control"] == "no-store"

    execution_service.complete_recovery.assert_called_once_with(
        execution_id=execution_record.id,
    )

    execution_service.run.assert_not_called()

    execution_service.verify_recovery.assert_not_called()

    session_dependency.assert_not_called()


@pytest.mark.parametrize(
    ("error", "status_code", "detail"),
    [
        (
            LookupError("Execution not found"),
            404,
            "Execution not found",
        ),
        (
            ExecutionSafetyError(
                "execution_not_pending_recovery",
            ),
            409,
            "Execution recovery rejected",
        ),
        (
            SQLAlchemyError(
                "Sensitive recovery database failure",
            ),
            503,
            "Execution data unavailable",
        ),
        (
            ValueError(
                "Sensitive internal recovery failure",
            ),
            500,
            "Recovery processing failed",
        ),
    ],
)
def test_reconcile_recovery_handles_service_failure(
    client,
    execution_record,
    execution_service,
    headers,
    urls,
    error,
    status_code,
    detail,
):
    execution_service.complete_recovery.side_effect = error

    response = client.post(
        urls["reconcile"],
        headers=headers,
    )

    assert response.status_code == status_code

    assert response.json() == {
        "detail": detail,
    }

    assert "Sensitive" not in response.text

    execution_service.complete_recovery.assert_called_once_with(
        execution_id=execution_record.id,
    )

    execution_service.run.assert_not_called()

    execution_service.verify_recovery.assert_not_called()
