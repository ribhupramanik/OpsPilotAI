from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models import (
    RemediationExecution,
    RemediationRecoveryAttempt,
)
from app.schemas.execution import (
    ExecutionCreatedResponse,
    ExecutionResponse,
    RecoveryAttemptResponse,
)

NOW = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)


@pytest.fixture
def execution_record():
    return RemediationExecution(
        id=uuid4(),
        remediation_attempt_id=uuid4(),
        approval_id=uuid4(),
        operator_id="test-operator",
        review_fingerprint="a" * 64,
        fingerprint_version=1,
        status="pending_recovery",
        plan_snapshot={
            "summary": "Recover the demo service",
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
        acknowledgement_received_at=NOW + timedelta(seconds=2),
        finished_at=None,
    )


@pytest.fixture
def recovery_attempt_record(execution_record):
    return RemediationRecoveryAttempt(
        execution_id=execution_record.id,
        attempt_number=1,
        claim_token=uuid4(),
        status="running",
        started_at=NOW + timedelta(seconds=80),
        lease_expires_at=NOW + timedelta(seconds=140),
        finished_at=None,
        error_code=None,
    )


def test_execution_created_response():
    execution_id = uuid4()

    response = ExecutionCreatedResponse(
        execution_id=execution_id,
    )

    assert response.model_dump(mode="json") == {
        "execution_id": str(execution_id),
    }


def test_execution_response_from_persisted_record(
    execution_record,
):
    response = ExecutionResponse.model_validate(
        execution_record,
    )

    assert response.model_dump() == {
        "id": execution_record.id,
        "remediation_attempt_id": (execution_record.remediation_attempt_id),
        "approval_id": execution_record.approval_id,
        "operator_id": execution_record.operator_id,
        "status": execution_record.status,
        "plan_snapshot": execution_record.plan_snapshot,
        "changes_state": True,
        "requires_approval": True,
        "action_results": execution_record.action_results,
        "verification_result": None,
        "error_code": None,
        "created_at": execution_record.created_at,
        "started_at": execution_record.started_at,
        "acknowledgement_received_at": (execution_record.acknowledgement_received_at),
        "finished_at": None,
    }


@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "running",
        "pending_recovery",
        "succeeded",
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_execution_response_supports_execution_statuses(
    execution_record,
    status,
):
    execution_record.status = status

    response = ExecutionResponse.model_validate(
        execution_record,
    )

    assert response.status == status


def test_execution_response_rejects_unknown_status(
    execution_record,
):
    execution_record.status = "unknown"

    with pytest.raises(ValidationError):
        ExecutionResponse.model_validate(
            execution_record,
        )


def test_execution_response_preserves_verification_evidence(
    execution_record,
):
    execution_record.status = "succeeded"

    execution_record.finished_at = NOW + timedelta(seconds=85)

    execution_record.verification_result = {
        "status": "verified",
        "evidence": {
            "health_endpoint_ok": True,
            "availability": 1.0,
            "request_rate": 4.818,
            "error_rate_percent": 0.0,
            "p95_latency_seconds": 0.0047,
            "minimum_sample_count": 12,
        },
    }

    response = ExecutionResponse.model_validate(
        execution_record,
    )

    assert response.verification_result == (execution_record.verification_result)

    assert response.finished_at == (execution_record.finished_at)


def test_execution_response_excludes_internal_review_fields(
    execution_record,
):
    response = ExecutionResponse.model_validate(
        execution_record,
    )

    payload = response.model_dump(mode="json")

    assert "review_fingerprint" not in payload

    assert "fingerprint_version" not in payload

    assert "_sa_instance_state" not in payload


def test_execution_response_serializes_identifiers(
    execution_record,
):
    response = ExecutionResponse.model_validate(
        execution_record,
    )

    payload = response.model_dump(mode="json")

    assert payload["id"] == str(
        execution_record.id,
    )

    assert payload["remediation_attempt_id"] == str(
        execution_record.remediation_attempt_id,
    )

    assert payload["approval_id"] == str(
        execution_record.approval_id,
    )

    assert payload["created_at"] == ("2026-12-06T08:00:00Z")


def test_recovery_attempt_response_from_persisted_record(
    recovery_attempt_record,
):
    record = recovery_attempt_record

    response = RecoveryAttemptResponse.model_validate(
        record,
    )

    assert response.model_dump() == {
        "execution_id": record.execution_id,
        "attempt_number": 1,
        "status": "running",
        "started_at": record.started_at,
        "lease_expires_at": record.lease_expires_at,
        "finished_at": None,
        "error_code": None,
    }


@pytest.mark.parametrize(
    "status",
    [
        "running",
        "succeeded",
        "retry",
        "indeterminate",
        "manual_review",
        "interrupted",
    ],
)
def test_recovery_attempt_response_supports_statuses(
    recovery_attempt_record,
    status,
):
    recovery_attempt_record.status = status

    response = RecoveryAttemptResponse.model_validate(
        recovery_attempt_record,
    )

    assert response.status == status


def test_recovery_attempt_response_rejects_unknown_status(
    recovery_attempt_record,
):
    recovery_attempt_record.status = "unknown"

    with pytest.raises(ValidationError):
        RecoveryAttemptResponse.model_validate(
            recovery_attempt_record,
        )


@pytest.mark.parametrize(
    "attempt_number",
    [
        0,
        -1,
        6,
    ],
)
def test_recovery_attempt_response_rejects_invalid_number(
    recovery_attempt_record,
    attempt_number,
):
    recovery_attempt_record.attempt_number = attempt_number

    with pytest.raises(ValidationError):
        RecoveryAttemptResponse.model_validate(
            recovery_attempt_record,
        )


@pytest.mark.parametrize(
    "attempt_number",
    [
        1,
        5,
    ],
)
def test_recovery_attempt_response_accepts_attempt_boundaries(
    recovery_attempt_record,
    attempt_number,
):
    recovery_attempt_record.attempt_number = attempt_number

    response = RecoveryAttemptResponse.model_validate(
        recovery_attempt_record,
    )

    assert response.attempt_number == attempt_number


def test_recovery_attempt_response_excludes_claim_token(
    recovery_attempt_record,
):
    response = RecoveryAttemptResponse.model_validate(
        recovery_attempt_record,
    )

    payload = response.model_dump(mode="json")

    assert "claim_token" not in payload

    assert (
        str(
            recovery_attempt_record.claim_token,
        )
        not in response.model_dump_json()
    )

    assert "_sa_instance_state" not in payload


def test_recovery_attempt_response_preserves_failure_details(
    recovery_attempt_record,
):
    record = recovery_attempt_record

    record.status = "retry"

    record.finished_at = record.started_at + timedelta(seconds=5)

    record.error_code = "recovery_evidence_expired"

    response = RecoveryAttemptResponse.model_validate(
        record,
    )

    assert response.status == "retry"

    assert response.finished_at == record.finished_at

    assert response.error_code == ("recovery_evidence_expired")
