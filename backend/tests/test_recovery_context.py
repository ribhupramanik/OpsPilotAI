from copy import deepcopy
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models import (
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import FaultState
from app.remediation.recovery_context import (
    RecoveryContext,
    reconstruct_recovery_context,
)
from app.remediation.reset_evidence import ResetEvidence

NOW = datetime(2026, 12, 5, 7, 30, tzinfo=UTC)

EVALUATED_AT = NOW - timedelta(seconds=1)
SCRAPED_AT = NOW - timedelta(seconds=5)
RECEIVED_AT = NOW + timedelta(seconds=3)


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
        generation=original_fault.generation + 1,
        mode="normal",
        changed_at=NOW + timedelta(seconds=2),
    )


@pytest.fixture
def evidence_snapshot():
    return {
        "target_instance": "demo-api:8000",
        "minimum_sample_count": 12,
        "availability": 1.0,
        "request_rate": 5.0,
        "error_rate_percent": 100.0,
        "p95_latency_seconds": 0.12,
    }


@pytest.fixture
def execution(
    original_fault,
    acknowledged_fault,
):
    return RemediationExecution(
        id=uuid4(),
        remediation_attempt_id=uuid4(),
        approval_id=uuid4(),
        operator_id="integration-operator",
        review_fingerprint="a" * 64,
        fingerprint_version=1,
        status="pending_recovery",
        plan_snapshot={
            "summary": "Recover the sandbox service",
            "actions": [
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Recover the observed fault",
                    "evidence_ids": ["E1"],
                }
                for action in (
                    "check_service_health",
                    "inspect_service_metrics",
                    "reset_demo_fault",
                )
            ],
            "limitations": [
                "Independent recovery verification required",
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
            {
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
            },
        ],
        verification_result=None,
        error_code=None,
        created_at=NOW - timedelta(seconds=20),
        started_at=NOW - timedelta(seconds=10),
        finished_at=None,
        acknowledgement_received_at=RECEIVED_AT,
    )


@pytest.fixture
def intent(
    execution,
    original_fault,
    evidence_snapshot,
):
    return RemediationResetIntent(
        execution_id=execution.id,
        action_index=2,
        fault_instance_id=original_fault.instance_id,
        fault_generation=original_fault.generation,
        fault_mode=original_fault.mode,
        fault_changed_at=original_fault.changed_at,
        evidence_evaluated_at=EVALUATED_AT,
        scraped_at=SCRAPED_AT,
        intended_at=NOW,
        evidence_snapshot=evidence_snapshot,
    )


def reconstruct(execution, intent):
    return reconstruct_recovery_context(
        execution=execution,
        intent=intent,
    )


def snapshot_record(record):
    return deepcopy(
        {
            column.name: getattr(record, column.name)
            for column in record.__table__.columns
        }
    )


def assert_invalid_context(execution, intent):
    original_execution = snapshot_record(execution)
    original_intent = snapshot_record(intent)

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_context",
    ) as captured:
        reconstruct(execution, intent)

    assert captured.value.code == "invalid_recovery_context"

    assert snapshot_record(execution) == original_execution
    assert snapshot_record(intent) == original_intent


def test_reconstructs_complete_recovery_context(
    execution,
    intent,
    original_fault,
    acknowledged_fault,
    evidence_snapshot,
):
    original_execution = snapshot_record(execution)
    original_intent = snapshot_record(intent)

    context = reconstruct(execution, intent)

    assert isinstance(context, RecoveryContext)

    assert context.execution_id == execution.id

    assert context.reset_evidence == ResetEvidence(
        fault=original_fault,
        evaluation_time=EVALUATED_AT,
        scraped_at=SCRAPED_AT,
        **evidence_snapshot,
    )

    assert context.acknowledged_fault == acknowledged_fault

    assert context.acknowledgement_received_at == RECEIVED_AT

    assert context.recovery_started_at == RECEIVED_AT

    assert context.earliest_verification_at == (RECEIVED_AT + timedelta(seconds=75))

    assert snapshot_record(execution) == original_execution
    assert snapshot_record(intent) == original_intent


def test_reconstructed_context_is_immutable(
    execution,
    intent,
):
    context = reconstruct(execution, intent)

    with pytest.raises(FrozenInstanceError):
        context.execution_id = uuid4()

    with pytest.raises(FrozenInstanceError):
        context.reset_evidence.availability = 0.0


def test_reconstructed_context_is_independent_of_orm_records(
    execution,
    intent,
):
    context = reconstruct(execution, intent)

    execution.action_results[-1]["details"]["after"]["generation"] = 999

    execution.acknowledgement_received_at = NOW + timedelta(minutes=5)

    intent.evidence_snapshot["request_rate"] = 0.0

    intent.fault_generation = 500

    assert context.acknowledged_fault.generation == 8

    assert context.reset_evidence.fault.generation == 7

    assert context.reset_evidence.request_rate == 5.0

    assert context.acknowledgement_received_at == RECEIVED_AT


@pytest.mark.parametrize(
    "offset",
    [
        0,
        2,
        10,
    ],
)
def test_observation_window_uses_later_acknowledgement_time(
    execution,
    intent,
    acknowledged_fault,
    offset,
):
    remote_acknowledged_at = NOW + timedelta(seconds=offset)

    updated_fault = acknowledged_fault.model_copy(
        update={
            "changed_at": remote_acknowledged_at,
        }
    )

    execution.action_results[-1]["details"]["after"] = updated_fault.model_dump(
        mode="json"
    )

    context = reconstruct(execution, intent)

    expected_start = max(
        remote_acknowledged_at,
        RECEIVED_AT,
    )

    assert context.recovery_started_at == expected_start

    assert context.earliest_verification_at == (expected_start + timedelta(seconds=75))


def test_accepts_historical_evidence_at_original_freshness_boundary(
    execution,
    intent,
):
    intent.scraped_at = NOW - timedelta(seconds=15)

    context = reconstruct(execution, intent)

    assert context.reset_evidence.scraped_at == (NOW - timedelta(seconds=15))

    assert context.earliest_verification_at == (RECEIVED_AT + timedelta(seconds=75))


@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "running",
        "succeeded",
        "failed",
        "blocked",
        "indeterminate",
    ],
)
def test_rejects_nonpending_recovery_execution(
    execution,
    intent,
    status,
):
    execution.status = status

    assert_invalid_context(execution, intent)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("approval_id", None),
        ("changes_state", False),
        ("requires_approval", False),
        ("started_at", None),
        ("started_at", NOW.replace(tzinfo=None)),
        ("created_at", NOW),
        ("finished_at", NOW),
        ("error_code", "unexpected_error"),
        ("verification_result", {"status": "verified"}),
        ("acknowledgement_received_at", None),
        (
            "acknowledgement_received_at",
            NOW.replace(tzinfo=None),
        ),
        (
            "acknowledgement_received_at",
            NOW - timedelta(seconds=1),
        ),
        (
            "acknowledgement_received_at",
            "2026-12-05T07:30:03Z",
        ),
    ],
)
def test_rejects_invalid_execution_metadata(
    execution,
    intent,
    field,
    value,
):
    setattr(execution, field, value)

    assert_invalid_context(execution, intent)


def test_rejects_missing_reset_intent(execution):
    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_context",
    ):
        reconstruct(execution, None)


def test_rejects_missing_execution(intent):
    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_context",
    ):
        reconstruct(None, intent)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("execution_id", uuid4()),
        ("action_index", 0),
        ("action_index", 3),
        ("action_index", True),
        ("fault_instance_id", uuid4()),
        ("fault_generation", 0),
        ("fault_generation", 8),
        ("fault_mode", "normal"),
        ("fault_mode", "high_latency"),
        (
            "fault_changed_at",
            NOW - timedelta(minutes=3),
        ),
        (
            "fault_changed_at",
            NOW.replace(tzinfo=None),
        ),
        (
            "evidence_evaluated_at",
            NOW + timedelta(seconds=1),
        ),
        (
            "evidence_evaluated_at",
            NOW - timedelta(seconds=11),
        ),
        (
            "evidence_evaluated_at",
            NOW.replace(tzinfo=None),
        ),
        (
            "scraped_at",
            NOW - timedelta(seconds=16),
        ),
        (
            "scraped_at",
            NOW + timedelta(seconds=1),
        ),
        (
            "scraped_at",
            NOW - timedelta(minutes=3),
        ),
        (
            "scraped_at",
            NOW.replace(tzinfo=None),
        ),
        (
            "intended_at",
            NOW - timedelta(seconds=2),
        ),
        (
            "intended_at",
            NOW + timedelta(seconds=4),
        ),
        (
            "intended_at",
            NOW.replace(tzinfo=None),
        ),
    ],
)
def test_rejects_invalid_reset_intent(
    execution,
    intent,
    field,
    value,
):
    setattr(intent, field, value)

    assert_invalid_context(execution, intent)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("target_instance", ""),
        ("target_instance", "   "),
        ("target_instance", " demo-api:8000"),
        ("target_instance", None),
        ("minimum_sample_count", 7),
        ("minimum_sample_count", True),
        ("minimum_sample_count", 12.0),
        ("availability", 0.0),
        ("availability", True),
        ("availability", 1.1),
        ("request_rate", 0.19),
        ("request_rate", -1.0),
        ("request_rate", "5.0"),
        ("error_rate_percent", 9.0),
        ("error_rate_percent", 101.0),
        ("p95_latency_seconds", -0.1),
    ],
)
def test_rejects_invalid_evidence_measurements(
    execution,
    intent,
    field,
    value,
):
    intent.evidence_snapshot[field] = value

    assert_invalid_context(execution, intent)


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
    ],
)
def test_rejects_nonfinite_evidence(
    execution,
    intent,
    value,
):
    intent.evidence_snapshot["request_rate"] = value

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_context",
    ):
        reconstruct(execution, intent)


@pytest.mark.parametrize(
    "snapshot",
    [
        None,
        [],
        {},
        "invalid",
    ],
)
def test_rejects_invalid_evidence_snapshot(
    execution,
    intent,
    snapshot,
):
    intent.evidence_snapshot = snapshot

    assert_invalid_context(execution, intent)


def test_rejects_missing_evidence_field(
    execution,
    intent,
):
    intent.evidence_snapshot.pop("request_rate")

    assert_invalid_context(execution, intent)


def test_rejects_unexpected_evidence_field(
    execution,
    intent,
):
    intent.evidence_snapshot["unexpected"] = True

    assert_invalid_context(execution, intent)


@pytest.mark.parametrize(
    "outcome",
    [
        "missing_results",
        "missing_reset_result",
        "extra_result",
        "failed_diagnostic",
        "incorrect_diagnostic",
        "unhealthy_diagnostic",
        "unavailable_metrics",
        "incorrect_reset_action",
        "failed_reset",
        "successful_reset_with_error",
        "incorrect_service",
        "missing_before",
        "missing_after",
        "invalid_before",
        "invalid_after",
        "before_instance_mismatch",
        "before_generation_mismatch",
        "before_mode_mismatch",
        "before_timestamp_mismatch",
        "after_instance_mismatch",
        "after_generation_mismatch",
        "after_mode_mismatch",
        "after_timestamp_too_early",
        "after_timestamp_naive",
    ],
)
def test_rejects_invalid_action_history(
    execution,
    intent,
    outcome,
):
    reset_result = execution.action_results[-1]

    details = reset_result["details"]

    if outcome == "missing_results":
        execution.action_results = []

    elif outcome == "missing_reset_result":
        execution.action_results.pop()

    elif outcome == "extra_result":
        execution.action_results.append(deepcopy(reset_result))

    elif outcome == "failed_diagnostic":
        execution.action_results[0]["status"] = "failed"

    elif outcome == "incorrect_diagnostic":
        execution.action_results[0]["action"] = "inspect_service_metrics"

    elif outcome == "unhealthy_diagnostic":
        execution.action_results[0]["details"]["health_endpoint_ok"] = False

    elif outcome == "unavailable_metrics":
        execution.action_results[1]["details"]["collection_status"] = "unavailable"

    elif outcome == "incorrect_reset_action":
        reset_result["action"] = "check_service_health"

    elif outcome == "failed_reset":
        reset_result["status"] = "failed"

    elif outcome == "successful_reset_with_error":
        reset_result["error_code"] = "unexpected_error"

    elif outcome == "incorrect_service":
        details["service_name"] = "another-service"

    elif outcome == "missing_before":
        details.pop("before")

    elif outcome == "missing_after":
        details.pop("after")

    elif outcome == "invalid_before":
        details["before"] = []

    elif outcome == "invalid_after":
        details["after"] = []

    elif outcome == "before_instance_mismatch":
        details["before"]["instance_id"] = str(uuid4())

    elif outcome == "before_generation_mismatch":
        details["before"]["generation"] = 6

    elif outcome == "before_mode_mismatch":
        details["before"]["mode"] = "high_latency"

    elif outcome == "before_timestamp_mismatch":
        details["before"]["changed_at"] = (NOW - timedelta(minutes=3)).isoformat()

    elif outcome == "after_instance_mismatch":
        details["after"]["instance_id"] = str(uuid4())

    elif outcome == "after_generation_mismatch":
        details["after"]["generation"] = 9

    elif outcome == "after_mode_mismatch":
        details["after"]["mode"] = "dependency_failure"

    elif outcome == "after_timestamp_too_early":
        details["after"]["changed_at"] = (NOW - timedelta(seconds=2)).isoformat()

    else:
        details["after"]["changed_at"] = NOW.replace(tzinfo=None).isoformat()

    assert_invalid_context(execution, intent)
