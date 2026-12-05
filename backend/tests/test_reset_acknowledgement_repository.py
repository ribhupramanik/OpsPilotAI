from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.execution_repository import (
    ExecutionConflictError,
    ExecutionRepository,
)
from app.remediation.fault_client import FaultState

NOW = datetime(2026, 12, 5, 7, 30, tzinfo=UTC)


@pytest.fixture
def original_fault():
    return FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="dependency_failure",
        changed_at=NOW - timedelta(minutes=2),
    )


@pytest.fixture
def acknowledged_fault(original_fault):
    return FaultState(
        instance_id=original_fault.instance_id,
        generation=8,
        mode="normal",
        changed_at=NOW + timedelta(seconds=2),
    )


@pytest.fixture
def execution():
    return RemediationExecution(
        id=uuid4(),
        remediation_attempt_id=uuid4(),
        approval_id=uuid4(),
        operator_id="integration-operator",
        review_fingerprint="a" * 64,
        fingerprint_version=1,
        status="running",
        plan_snapshot={
            "summary": "Recover the sandbox service",
            "actions": [
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Recover the observed failure",
                    "evidence_ids": ["E1"],
                }
                for action in (
                    "check_service_health",
                    "inspect_service_metrics",
                    "reset_demo_fault",
                )
            ],
            "limitations": [
                "Sandbox recovery only",
            ],
        },
        changes_state=True,
        requires_approval=True,
        action_results=[
            {
                "action": "check_service_health",
                "status": "succeeded",
                "details": {
                    "service_name": "demo-api",
                    "health_endpoint_ok": True,
                },
            },
            {
                "action": "inspect_service_metrics",
                "status": "succeeded",
                "details": {
                    "service_name": "demo-api",
                    "collection_status": "available",
                },
            },
        ],
        verification_result=None,
        error_code=None,
        created_at=NOW - timedelta(seconds=20),
        started_at=NOW - timedelta(seconds=10),
        finished_at=None,
        acknowledgement_received_at=None,
    )


@pytest.fixture
def reset_intent(execution, original_fault):
    return RemediationResetIntent(
        execution_id=execution.id,
        action_index=2,
        fault_instance_id=original_fault.instance_id,
        fault_generation=original_fault.generation,
        fault_mode=original_fault.mode,
        fault_changed_at=original_fault.changed_at,
        evidence_evaluated_at=NOW - timedelta(seconds=1),
        scraped_at=NOW - timedelta(seconds=5),
        intended_at=NOW,
        evidence_snapshot={
            "target_instance": "demo-api:8000",
            "minimum_sample_count": 12,
            "availability": 1.0,
            "request_rate": 5.0,
            "error_rate_percent": 100.0,
            "p95_latency_seconds": 0.12,
        },
    )


@pytest.fixture
def reset_result(
    original_fault,
    acknowledged_fault,
):
    return {
        "action": "reset_demo_fault",
        "status": "succeeded",
        "details": {
            "service_name": "demo-api",
            "before": original_fault.model_dump(
                mode="json",
            ),
            "after": acknowledged_fault.model_dump(
                mode="json",
            ),
        },
    }


@pytest.fixture
def session(execution, reset_intent):
    database_session = Mock(spec=Session)

    def get_record(model, identity, **kwargs):
        if model is RemediationExecution:
            return execution

        if model is RemediationResetIntent:
            return reset_intent

        raise AssertionError("Unexpected database model")

    database_session.get.side_effect = get_record

    return database_session


@pytest.fixture
def repository(session):
    return ExecutionRepository(session)


def snapshot_execution(execution):
    return {
        "status": execution.status,
        "action_results": deepcopy(
            execution.action_results,
        ),
        "acknowledgement_received_at": (execution.acknowledgement_received_at),
        "started_at": execution.started_at,
        "finished_at": execution.finished_at,
        "verification_result": deepcopy(
            execution.verification_result,
        ),
        "error_code": execution.error_code,
    }


def assert_no_transaction_completion(session):
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def assert_rejected_without_mutation(
    repository,
    session,
    execution,
    result,
    *,
    action_index=2,
    received_at=NOW + timedelta(seconds=3),
    expected_error=ExecutionConflictError,
):
    original = snapshot_execution(execution)

    with pytest.raises(expected_error):
        repository.record_reset_acknowledgement(
            execution.id,
            action_index=action_index,
            result=result,
            acknowledgement_received_at=received_at,
        )

    assert snapshot_execution(execution) == original

    session.flush.assert_not_called()

    assert_no_transaction_completion(session)


def test_record_reset_acknowledgement_atomically(
    repository,
    session,
    execution,
    reset_result,
):
    received_at = NOW + timedelta(seconds=3)

    original_results = execution.action_results

    expected_results = [
        *deepcopy(original_results),
        deepcopy(reset_result),
    ]

    original_started_at = execution.started_at

    def verify_atomic_flush():
        assert execution.status == "pending_recovery"

        assert execution.action_results == expected_results

        assert execution.acknowledgement_received_at == received_at

        assert execution.started_at == original_started_at
        assert execution.finished_at is None
        assert execution.verification_result is None
        assert execution.error_code is None

    session.flush.side_effect = verify_atomic_flush

    repository.record_reset_acknowledgement(
        execution.id,
        action_index=2,
        result=reset_result,
        acknowledgement_received_at=received_at,
    )

    assert execution.status == "pending_recovery"

    assert execution.action_results == expected_results

    assert execution.action_results is not original_results

    assert execution.action_results[-1] is not reset_result

    assert execution.action_results[-1]["details"] is not reset_result["details"]

    reset_result["details"]["after"]["generation"] = 999

    assert execution.action_results[-1]["details"]["after"]["generation"] == 8

    assert session.get.call_args_list == [
        call(
            RemediationExecution,
            execution.id,
            with_for_update=True,
            populate_existing=True,
        ),
        call(
            RemediationResetIntent,
            execution.id,
            populate_existing=True,
        ),
    ]

    session.flush.assert_called_once_with()

    assert_no_transaction_completion(session)


def test_record_acknowledgement_rejects_missing_execution(
    repository,
    session,
    execution,
    reset_result,
):
    session.get.side_effect = None
    session.get.return_value = None

    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
        expected_error=LookupError,
    )


def test_record_acknowledgement_rejects_missing_intent(
    repository,
    session,
    execution,
    reset_result,
):
    session.get.side_effect = [
        execution,
        None,
    ]

    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
    )


@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "pending_recovery",
        "succeeded",
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_record_acknowledgement_rejects_nonrunning_execution(
    repository,
    session,
    execution,
    reset_result,
    status,
):
    execution.status = status

    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
    )


@pytest.mark.parametrize(
    "outcome",
    [
        "missing_approval",
        "diagnostic_only",
        "approval_not_required",
        "missing_start_time",
        "existing_acknowledgement",
        "existing_verification",
        "incomplete_diagnostics",
        "failed_diagnostic",
        "incorrect_diagnostic",
        "unhealthy_diagnostic",
        "unavailable_metrics",
        "nonfinal_reset",
    ],
)
def test_record_acknowledgement_rejects_invalid_execution_context(
    repository,
    session,
    execution,
    reset_result,
    outcome,
):
    if outcome == "missing_approval":
        execution.approval_id = None

    elif outcome == "diagnostic_only":
        execution.changes_state = False

    elif outcome == "approval_not_required":
        execution.requires_approval = False

    elif outcome == "missing_start_time":
        execution.started_at = None

    elif outcome == "existing_acknowledgement":
        execution.acknowledgement_received_at = NOW

    elif outcome == "existing_verification":
        execution.verification_result = {
            "status": "verified",
        }

    elif outcome == "incomplete_diagnostics":
        execution.action_results.pop()

    elif outcome == "failed_diagnostic":
        execution.action_results[0]["status"] = "failed"

    elif outcome == "incorrect_diagnostic":
        execution.action_results[0]["action"] = "inspect_service_metrics"

    elif outcome == "unhealthy_diagnostic":
        execution.action_results[0]["details"]["health_endpoint_ok"] = False

    elif outcome == "unavailable_metrics":
        execution.action_results[1]["details"]["collection_status"] = "unavailable"

    else:
        execution.plan_snapshot["actions"].append(
            deepcopy(execution.plan_snapshot["actions"][0])
        )

    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
    )


@pytest.mark.parametrize(
    "action_index",
    [
        -1,
        0,
        1,
        3,
        True,
    ],
)
def test_record_acknowledgement_rejects_invalid_action_index(
    repository,
    session,
    execution,
    reset_result,
    action_index,
):
    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
        action_index=action_index,
    )


@pytest.mark.parametrize(
    "outcome",
    [
        "execution_mismatch",
        "action_index_mismatch",
    ],
)
def test_record_acknowledgement_rejects_invalid_intent(
    repository,
    session,
    execution,
    reset_intent,
    reset_result,
    outcome,
):
    if outcome == "execution_mismatch":
        reset_intent.execution_id = uuid4()

    else:
        reset_intent.action_index = 3

    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
    )


@pytest.mark.parametrize(
    "received_at",
    [
        None,
        "2026-12-05T07:30:03Z",
        NOW.replace(tzinfo=None),
        NOW - timedelta(seconds=1),
    ],
)
def test_record_acknowledgement_rejects_invalid_receipt_time(
    repository,
    session,
    execution,
    reset_result,
    received_at,
):
    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
        received_at=received_at,
        expected_error=ValueError,
    )


@pytest.mark.parametrize(
    "outcome",
    [
        "not_dictionary",
        "incorrect_action",
        "failed_reset",
        "unexpected_error",
        "missing_details",
        "incorrect_service",
        "missing_before",
        "missing_after",
        "invalid_before",
        "invalid_after",
        "original_instance_mismatch",
        "original_generation_mismatch",
        "original_mode_mismatch",
        "original_timestamp_mismatch",
        "acknowledged_instance_mismatch",
        "acknowledged_generation_mismatch",
        "acknowledged_mode_mismatch",
        "acknowledged_timestamp_too_early",
        "acknowledged_timestamp_naive",
    ],
)
def test_record_acknowledgement_rejects_invalid_reset_result(
    repository,
    session,
    execution,
    reset_result,
    outcome,
):
    if outcome == "not_dictionary":
        reset_result = []

    elif outcome == "incorrect_action":
        reset_result["action"] = "check_service_health"

    elif outcome == "failed_reset":
        reset_result["status"] = "failed"

    elif outcome == "unexpected_error":
        reset_result["error_code"] = "unexpected_error"

    elif outcome == "missing_details":
        reset_result.pop("details")

    elif outcome == "incorrect_service":
        reset_result["details"]["service_name"] = "another-service"

    elif outcome == "missing_before":
        reset_result["details"].pop("before")

    elif outcome == "missing_after":
        reset_result["details"].pop("after")

    elif outcome == "invalid_before":
        reset_result["details"]["before"] = []

    elif outcome == "invalid_after":
        reset_result["details"]["after"] = []

    elif outcome == "original_instance_mismatch":
        reset_result["details"]["before"]["instance_id"] = str(uuid4())

    elif outcome == "original_generation_mismatch":
        reset_result["details"]["before"]["generation"] = 6

    elif outcome == "original_mode_mismatch":
        reset_result["details"]["before"]["mode"] = "high_latency"

    elif outcome == "original_timestamp_mismatch":
        reset_result["details"]["before"]["changed_at"] = (
            NOW - timedelta(minutes=3)
        ).isoformat()

    elif outcome == "acknowledged_instance_mismatch":
        reset_result["details"]["after"]["instance_id"] = str(uuid4())

    elif outcome == "acknowledged_generation_mismatch":
        reset_result["details"]["after"]["generation"] = 9

    elif outcome == "acknowledged_mode_mismatch":
        reset_result["details"]["after"]["mode"] = "dependency_failure"

    elif outcome == "acknowledged_timestamp_too_early":
        reset_result["details"]["after"]["changed_at"] = (
            NOW - timedelta(seconds=2)
        ).isoformat()

    else:
        reset_result["details"]["after"]["changed_at"] = NOW.replace(
            tzinfo=None
        ).isoformat()

    assert_rejected_without_mutation(
        repository,
        session,
        execution,
        reset_result,
        expected_error=ValueError,
    )
