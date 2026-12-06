from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationRecoveryAttempt,
    RemediationResetIntent,
)
from app.remediation import execution_service as execution_service_module
from app.remediation import reconciliation_service
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_repository import (
    ExecutionConflictError,
    ExecutionRepository,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.execution_service import ExecutionService
from app.remediation.fault_client import FaultState
from app.remediation.reconciliation_service import (
    RecoveryReconciliationService,
)
from app.remediation.recovery_attempt_repository import (
    RecoveryAttemptRepository,
    RecoveryClaim,
)
from app.remediation.recovery_context import (
    RecoveryContext,
    reconstruct_recovery_context,
)
from app.remediation.recovery_evidence import RecoveryEvidence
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


@pytest.fixture
def recovery_service_harness(
    execution,
    intent,
):
    session = Mock(spec=Session)

    def get_record(model, identity, **kwargs):
        records = {
            RemediationExecution: execution,
            RemediationResetIntent: intent,
        }

        assert identity == execution.id

        return records.get(model)

    session.get.side_effect = get_record

    factory = Mock(return_value=session)

    dispatcher = Mock(spec=ActionDispatcher)

    clock = Mock(
        return_value=RECEIVED_AT + timedelta(seconds=75),
    )

    def read_clock():
        session.close.assert_called_once_with()

        return clock.return_value

    clock.side_effect = read_clock

    service = ExecutionService(
        session_factory=factory,
        dispatcher=dispatcher,
        clock=clock,
    )

    return SimpleNamespace(
        service=service,
        execution=execution,
        intent=intent,
        session=session,
        factory=factory,
        dispatcher=dispatcher,
        clock=clock,
    )


def prepare_recovery(harness):
    return harness.service.prepare_recovery(
        execution_id=harness.execution.id,
    )


def assert_read_only_recovery(harness):
    harness.factory.assert_called_once_with()

    harness.session.close.assert_called_once_with()

    harness.session.commit.assert_not_called()
    harness.session.flush.assert_not_called()
    harness.session.add.assert_not_called()
    harness.session.delete.assert_not_called()
    harness.session.execute.assert_not_called()

    assert harness.dispatcher.mock_calls == []


def assert_recovery_records_loaded(harness):
    assert harness.session.get.call_args_list == [
        call(
            RemediationExecution,
            harness.execution.id,
            populate_existing=True,
        ),
        call(
            RemediationResetIntent,
            harness.execution.id,
            populate_existing=True,
        ),
    ]


@pytest.mark.parametrize(
    "offset",
    [
        timedelta(0),
        timedelta(microseconds=1),
        timedelta(seconds=1),
        timedelta(days=1),
    ],
)
def test_recovery_eligibility_returns_context(
    recovery_service_harness,
    offset,
):
    harness = recovery_service_harness

    harness.clock.return_value = RECEIVED_AT + timedelta(seconds=75) + offset

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    expected_context = reconstruct(
        harness.execution,
        harness.intent,
    )

    context = prepare_recovery(harness)

    assert context == expected_context

    assert isinstance(context, RecoveryContext)

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.clock.assert_called_once_with()
    harness.session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "elapsed",
    [
        timedelta(0),
        timedelta(seconds=74),
        timedelta(
            seconds=74,
            microseconds=999999,
        ),
    ],
)
def test_recovery_eligibility_rejects_premature_verification(
    recovery_service_harness,
    elapsed,
):
    harness = recovery_service_harness

    harness.clock.return_value = RECEIVED_AT + elapsed

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="recovery_window_incomplete",
    ) as captured:
        prepare_recovery(harness)

    assert captured.value.code == ("recovery_window_incomplete")

    assert harness.execution.status == "pending_recovery"

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.clock.assert_called_once_with()
    harness.session.rollback.assert_not_called()


@pytest.mark.parametrize(
    ("elapsed", "expected_error"),
    [
        (
            timedelta(seconds=-1),
            "invalid_recovery_timestamp",
        ),
        (
            timedelta(seconds=74),
            "recovery_window_incomplete",
        ),
        (
            timedelta(seconds=75),
            None,
        ),
    ],
)
def test_recovery_eligibility_respects_later_remote_acknowledgement(
    recovery_service_harness,
    acknowledged_fault,
    elapsed,
    expected_error,
):
    harness = recovery_service_harness

    remote_acknowledged_at = NOW + timedelta(seconds=10)

    updated_fault = acknowledged_fault.model_copy(
        update={
            "changed_at": remote_acknowledged_at,
        },
    )

    harness.execution.action_results[-1]["details"]["after"] = updated_fault.model_dump(
        mode="json"
    )

    harness.clock.return_value = remote_acknowledged_at + elapsed

    if expected_error is None:
        context = prepare_recovery(harness)

        assert context.recovery_started_at == (remote_acknowledged_at)

        assert context.earliest_verification_at == (
            remote_acknowledged_at + timedelta(seconds=75)
        )

    else:
        with pytest.raises(
            ExecutionSafetyError,
            match=expected_error,
        ) as captured:
            prepare_recovery(harness)

        assert captured.value.code == expected_error

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.clock.assert_called_once_with()
    harness.session.rollback.assert_not_called()


@pytest.mark.parametrize(
    ("microseconds", "eligible"),
    [
        (500, False),
        (1000, True),
    ],
)
def test_recovery_eligibility_respects_query_timestamp_precision(
    recovery_service_harness,
    microseconds,
    eligible,
):
    harness = recovery_service_harness

    fractional_receipt = RECEIVED_AT + timedelta(microseconds=500)

    harness.execution.acknowledgement_received_at = fractional_receipt

    harness.clock.return_value = (
        RECEIVED_AT + timedelta(seconds=75) + timedelta(microseconds=microseconds)
    )

    if eligible:
        context = prepare_recovery(harness)

        assert context.acknowledgement_received_at == (fractional_receipt)

    else:
        with pytest.raises(
            ExecutionSafetyError,
            match="recovery_window_incomplete",
        ):
            prepare_recovery(harness)

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.clock.assert_called_once_with()
    harness.session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "current_time",
    [
        None,
        "2026-12-05T07:31:18Z",
        NOW.replace(tzinfo=None),
        RECEIVED_AT - timedelta(microseconds=1),
    ],
)
def test_recovery_eligibility_rejects_invalid_clock(
    recovery_service_harness,
    current_time,
):
    harness = recovery_service_harness

    harness.clock.return_value = current_time

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_timestamp",
    ) as captured:
        prepare_recovery(harness)

    assert captured.value.code == ("invalid_recovery_timestamp")

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.clock.assert_called_once_with()
    harness.session.rollback.assert_not_called()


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
def test_recovery_eligibility_rejects_nonpending_execution(
    recovery_service_harness,
    status,
):
    harness = recovery_service_harness

    harness.execution.status = status

    with pytest.raises(
        ExecutionSafetyError,
        match="execution_not_pending_recovery",
    ) as captured:
        prepare_recovery(harness)

    assert captured.value.code == ("execution_not_pending_recovery")

    harness.session.get.assert_called_once_with(
        RemediationExecution,
        harness.execution.id,
        populate_existing=True,
    )

    harness.clock.assert_not_called()

    assert_read_only_recovery(harness)

    harness.session.rollback.assert_called_once_with()


def test_recovery_eligibility_rejects_missing_execution(
    recovery_service_harness,
):
    harness = recovery_service_harness

    harness.session.get.side_effect = None
    harness.session.get.return_value = None

    with pytest.raises(
        LookupError,
        match="Execution not found",
    ):
        prepare_recovery(harness)

    harness.session.get.assert_called_once_with(
        RemediationExecution,
        harness.execution.id,
        populate_existing=True,
    )

    harness.clock.assert_not_called()

    assert_read_only_recovery(harness)

    harness.session.rollback.assert_called_once_with()


def test_recovery_eligibility_rejects_missing_intent(
    recovery_service_harness,
):
    harness = recovery_service_harness

    harness.session.get.side_effect = [
        harness.execution,
        None,
    ]

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_context",
    ):
        prepare_recovery(harness)

    harness.clock.assert_not_called()

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.session.rollback.assert_called_once_with()


def test_recovery_eligibility_rejects_invalid_persisted_context(
    recovery_service_harness,
):
    harness = recovery_service_harness

    harness.intent.evidence_snapshot["minimum_sample_count"] = 0

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_context",
    ):
        prepare_recovery(harness)

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.clock.assert_not_called()

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.session.rollback.assert_called_once_with()


@pytest.mark.parametrize(
    "failing_read",
    [
        "execution",
        "intent",
    ],
)
def test_recovery_eligibility_propagates_database_failure(
    recovery_service_harness,
    failing_read,
):
    harness = recovery_service_harness

    error = SQLAlchemyError("Synthetic recovery context read failure")

    if failing_read == "execution":
        harness.session.get.side_effect = error

    else:
        harness.session.get.side_effect = [
            harness.execution,
            error,
        ]

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic recovery context read failure",
    ):
        prepare_recovery(harness)

    if failing_read == "execution":
        harness.session.get.assert_called_once_with(
            RemediationExecution,
            harness.execution.id,
            populate_existing=True,
        )

    else:
        assert_recovery_records_loaded(harness)

    harness.clock.assert_not_called()

    assert_read_only_recovery(harness)

    harness.session.rollback.assert_called_once_with()


def test_recovery_eligibility_propagates_clock_failure(
    recovery_service_harness,
):
    harness = recovery_service_harness

    def fail_clock():
        harness.session.close.assert_called_once_with()

        raise RuntimeError("Synthetic recovery clock failure")

    harness.clock.side_effect = fail_clock

    with pytest.raises(
        RuntimeError,
        match="Synthetic recovery clock failure",
    ):
        prepare_recovery(harness)

    assert_recovery_records_loaded(harness)
    assert_read_only_recovery(harness)

    harness.clock.assert_called_once_with()
    harness.session.rollback.assert_not_called()


VERIFICATION_AT = RECEIVED_AT + timedelta(seconds=75)

VERIFICATION_COMPLETED_AT = VERIFICATION_AT + timedelta(seconds=2)


@pytest.fixture
def verified_recovery_evidence(
    acknowledged_fault,
):
    return RecoveryEvidence(
        fault=acknowledged_fault,
        evaluation_time=VERIFICATION_AT,
        scraped_at=VERIFICATION_AT - timedelta(seconds=5),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        health_endpoint_ok=True,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=0.0,
        p95_latency_seconds=0.12,
    )


@pytest.fixture
def recovery_verification_harness(
    recovery_service_harness,
    verified_recovery_evidence,
):
    harness = recovery_service_harness

    harness.clock.return_value = VERIFICATION_AT

    harness.context = reconstruct(
        harness.execution,
        harness.intent,
    )

    harness.recovery_evidence = verified_recovery_evidence

    harness.verification_completed_at = VERIFICATION_COMPLETED_AT

    def verify_independently(**kwargs):
        harness.session.close.assert_called_once_with()

        harness.session.commit.assert_not_called()

        assert kwargs == {
            "reset_evidence": harness.context.reset_evidence,
            "acknowledged_fault": (harness.context.acknowledged_fault),
            "acknowledgement_received_at": (
                harness.context.acknowledgement_received_at
            ),
            "clock": harness.clock,
        }

        harness.clock.return_value = harness.verification_completed_at

        return harness.recovery_evidence

    harness.dispatcher.verify_recovery.side_effect = verify_independently

    return harness


def verify_recovery(harness):
    return harness.service.verify_recovery(
        execution_id=harness.execution.id,
    )


def assert_verification_did_not_mutate(
    harness,
    original_execution,
    original_intent,
):
    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.factory.assert_called_once_with()

    harness.session.close.assert_called_once_with()

    harness.session.commit.assert_not_called()
    harness.session.flush.assert_not_called()
    harness.session.add.assert_not_called()
    harness.session.delete.assert_not_called()
    harness.session.execute.assert_not_called()

    harness.dispatcher.execute.assert_not_called()

    harness.dispatcher.get_fault_state.assert_not_called()

    harness.dispatcher.collect_reset_evidence.assert_not_called()


def assert_independent_verifier_called(harness):
    assert harness.dispatcher.mock_calls == [
        call.verify_recovery(
            reset_evidence=harness.context.reset_evidence,
            acknowledged_fault=(harness.context.acknowledged_fault),
            acknowledgement_received_at=(harness.context.acknowledgement_received_at),
            clock=harness.clock,
        ),
    ]


def test_recovery_orchestration_returns_validated_evidence(
    recovery_verification_harness,
):
    harness = recovery_verification_harness

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    result = verify_recovery(harness)

    assert result == harness.recovery_evidence

    assert isinstance(result, RecoveryEvidence)

    assert harness.execution.status == "pending_recovery"

    assert harness.execution.finished_at is None

    assert harness.execution.verification_result is None

    assert_recovery_records_loaded(harness)

    assert_independent_verifier_called(harness)

    assert_verification_did_not_mutate(
        harness,
        original_execution,
        original_intent,
    )

    assert harness.clock.call_count == 2

    harness.session.rollback.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        (
            "nonpending_execution",
            "execution_not_pending_recovery",
        ),
        (
            "missing_intent",
            "invalid_recovery_context",
        ),
        (
            "invalid_context",
            "invalid_recovery_context",
        ),
        (
            "premature_verification",
            "recovery_window_incomplete",
        ),
        (
            "invalid_clock",
            "invalid_recovery_timestamp",
        ),
    ],
)
def test_recovery_orchestration_rejects_ineligible_execution(
    recovery_verification_harness,
    scenario,
    expected_error,
):
    harness = recovery_verification_harness

    if scenario == "nonpending_execution":
        harness.execution.status = "running"

    elif scenario == "missing_intent":
        harness.session.get.side_effect = [
            harness.execution,
            None,
        ]

    elif scenario == "invalid_context":
        harness.intent.evidence_snapshot["minimum_sample_count"] = 0

    elif scenario == "premature_verification":
        harness.clock.return_value = VERIFICATION_AT - timedelta(microseconds=1)

    else:
        harness.clock.return_value = None

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match=expected_error,
    ) as captured:
        verify_recovery(harness)

    assert captured.value.code == expected_error

    assert harness.dispatcher.mock_calls == []

    assert_verification_did_not_mutate(
        harness,
        original_execution,
        original_intent,
    )


def test_recovery_orchestration_rejects_missing_execution(
    recovery_verification_harness,
):
    harness = recovery_verification_harness

    harness.session.get.side_effect = None

    harness.session.get.return_value = None

    with pytest.raises(
        LookupError,
        match="Execution not found",
    ):
        verify_recovery(harness)

    assert_read_only_recovery(harness)

    harness.clock.assert_not_called()

    harness.session.rollback.assert_called_once_with()


@pytest.mark.parametrize(
    "error_code",
    [
        "recovery_fault_state_unavailable",
        "recovery_fault_state_changed",
        "recovery_health_check_failed",
        "recovery_latency_elevated",
    ],
)
def test_recovery_orchestration_propagates_verification_failure(
    recovery_verification_harness,
    error_code,
):
    harness = recovery_verification_harness

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    error = ExecutionSafetyError(error_code)

    def fail_verification(**kwargs):
        harness.session.close.assert_called_once_with()

        raise error

    harness.dispatcher.verify_recovery.side_effect = fail_verification

    with pytest.raises(
        ExecutionSafetyError,
        match=error_code,
    ) as captured:
        verify_recovery(harness)

    assert captured.value is error

    assert harness.execution.status == "pending_recovery"

    assert_independent_verifier_called(harness)

    assert_verification_did_not_mutate(
        harness,
        original_execution,
        original_intent,
    )

    harness.clock.assert_called_once_with()

    harness.session.rollback.assert_not_called()


def test_recovery_orchestration_propagates_unexpected_failure(
    recovery_verification_harness,
):
    harness = recovery_verification_harness

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    error = RuntimeError("Synthetic independent verification failure")

    harness.dispatcher.verify_recovery.side_effect = error

    with pytest.raises(
        RuntimeError,
        match="Synthetic independent verification failure",
    ) as captured:
        verify_recovery(harness)

    assert captured.value is error

    assert_independent_verifier_called(harness)

    assert_verification_did_not_mutate(
        harness,
        original_execution,
        original_intent,
    )

    harness.clock.assert_called_once_with()


@pytest.mark.parametrize(
    "result",
    [
        None,
        {},
        "verified",
        True,
    ],
)
def test_recovery_orchestration_rejects_invalid_evidence_type(
    recovery_verification_harness,
    result,
):
    harness = recovery_verification_harness

    harness.recovery_evidence = result

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_evidence",
    ):
        verify_recovery(harness)

    assert_independent_verifier_called(harness)

    harness.session.commit.assert_not_called()

    harness.dispatcher.execute.assert_not_called()

    assert harness.execution.status == "pending_recovery"


@pytest.mark.parametrize(
    ("field", "value", "expected_error"),
    [
        (
            "target_instance",
            "different-target:8000",
            "recovery_target_mismatch",
        ),
        (
            "minimum_sample_count",
            7,
            "recovery_window_incomplete",
        ),
        (
            "health_endpoint_ok",
            False,
            "recovery_health_check_failed",
        ),
        (
            "availability",
            0.0,
            "recovery_target_unavailable",
        ),
        (
            "request_rate",
            0.19,
            "insufficient_recovery_traffic",
        ),
        (
            "error_rate_percent",
            10.0,
            "recovery_error_rate_elevated",
        ),
        (
            "p95_latency_seconds",
            0.5,
            "recovery_latency_elevated",
        ),
        (
            "availability",
            True,
            "invalid_recovery_metrics",
        ),
        (
            "request_rate",
            float("inf"),
            "invalid_recovery_metrics",
        ),
        (
            "error_rate_percent",
            -1.0,
            "invalid_recovery_metrics",
        ),
        (
            "p95_latency_seconds",
            -0.1,
            "invalid_recovery_metrics",
        ),
        (
            "evaluation_time",
            VERIFICATION_AT.replace(tzinfo=None),
            "invalid_recovery_timestamp",
        ),
        (
            "evaluation_time",
            VERIFICATION_COMPLETED_AT + timedelta(seconds=1),
            "invalid_recovery_timestamp",
        ),
        (
            "scraped_at",
            VERIFICATION_AT + timedelta(seconds=1),
            "invalid_recovery_timestamp",
        ),
        (
            "scraped_at",
            VERIFICATION_COMPLETED_AT - timedelta(seconds=16),
            "recovery_evidence_expired",
        ),
    ],
)
def test_recovery_orchestration_revalidates_returned_evidence(
    recovery_verification_harness,
    field,
    value,
    expected_error,
):
    harness = recovery_verification_harness

    harness.recovery_evidence = replace(
        harness.recovery_evidence,
        **{field: value},
    )

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match=expected_error,
    ) as captured:
        verify_recovery(harness)

    assert captured.value.code == expected_error

    assert_independent_verifier_called(harness)

    assert_verification_did_not_mutate(
        harness,
        original_execution,
        original_intent,
    )

    assert harness.execution.status == "pending_recovery"


@pytest.mark.parametrize(
    "field",
    [
        "instance_id",
        "generation",
        "mode",
        "changed_at",
    ],
)
def test_recovery_orchestration_rejects_changed_fault_identity(
    recovery_verification_harness,
    field,
):
    harness = recovery_verification_harness

    fault = harness.recovery_evidence.fault

    changes = {
        "instance_id": uuid4(),
        "generation": fault.generation + 1,
        "mode": "dependency_failure",
        "changed_at": fault.changed_at + timedelta(seconds=1),
    }

    changed_fault = fault.model_copy(
        update={
            field: changes[field],
        },
    )

    harness.recovery_evidence = replace(
        harness.recovery_evidence,
        fault=changed_fault,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="recovery_fault_state_changed",
    ):
        verify_recovery(harness)

    assert_independent_verifier_called(harness)

    harness.session.commit.assert_not_called()

    harness.dispatcher.execute.assert_not_called()

    assert harness.execution.status == "pending_recovery"


def test_recovery_orchestration_enforces_local_receipt_window(
    recovery_verification_harness,
):
    harness = recovery_verification_harness

    early_evaluation_at = VERIFICATION_AT - timedelta(milliseconds=500)

    assert (
        early_evaluation_at - harness.context.acknowledged_fault.changed_at
    ) >= timedelta(seconds=75)

    assert early_evaluation_at < harness.context.earliest_verification_at

    harness.recovery_evidence = replace(
        harness.recovery_evidence,
        evaluation_time=early_evaluation_at,
        scraped_at=(early_evaluation_at - timedelta(seconds=5)),
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="recovery_window_incomplete",
    ):
        verify_recovery(harness)

    assert_independent_verifier_called(harness)

    harness.session.commit.assert_not_called()

    harness.dispatcher.execute.assert_not_called()

    assert harness.execution.status == "pending_recovery"


@pytest.mark.parametrize(
    "completed_at",
    [
        None,
        "2026-12-05T07:31:20Z",
        VERIFICATION_COMPLETED_AT.replace(tzinfo=None),
        VERIFICATION_AT - timedelta(microseconds=1),
    ],
)
def test_recovery_orchestration_rejects_invalid_completion_clock(
    recovery_verification_harness,
    completed_at,
):
    harness = recovery_verification_harness

    harness.verification_completed_at = completed_at

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_timestamp",
    ):
        verify_recovery(harness)

    assert_independent_verifier_called(harness)

    harness.session.commit.assert_not_called()

    harness.dispatcher.execute.assert_not_called()

    assert harness.execution.status == "pending_recovery"

    assert harness.clock.call_count == 2


def test_recovery_orchestration_accepts_exact_freshness_boundary(
    recovery_verification_harness,
):
    harness = recovery_verification_harness

    harness.verification_completed_at = (
        harness.recovery_evidence.scraped_at + timedelta(seconds=15)
    )

    result = verify_recovery(harness)

    assert result == harness.recovery_evidence

    assert_independent_verifier_called(harness)

    harness.session.commit.assert_not_called()

    harness.dispatcher.execute.assert_not_called()

    assert harness.execution.status == "pending_recovery"


@pytest.fixture
def recovery_finalization_harness(
    recovery_verification_harness,
):
    harness = recovery_verification_harness

    harness.repository = ExecutionRepository(
        harness.session,
    )

    harness.clock.side_effect = None

    harness.clock.return_value = VERIFICATION_COMPLETED_AT

    return harness


def prepare_verified_recovery(harness):
    return harness.repository.prepare_verified_recovery(
        harness.execution.id,
        expected_context=harness.context,
        evidence=harness.recovery_evidence,
        clock=harness.clock,
    )


def assert_finalization_records_loaded(harness):
    assert harness.session.get.call_args_list == [
        call(
            RemediationExecution,
            harness.execution.id,
            with_for_update=True,
            populate_existing=True,
        ),
        call(
            RemediationResetIntent,
            harness.execution.id,
            populate_existing=True,
        ),
    ]


def assert_repository_transaction_ownership(harness):
    harness.session.commit.assert_not_called()
    harness.session.rollback.assert_not_called()
    harness.session.close.assert_not_called()

    assert harness.dispatcher.mock_calls == []


def assert_finalization_rejected(
    harness,
    *,
    expected_exception,
    expected_message,
):
    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        expected_exception,
        match=expected_message,
    ) as captured:
        prepare_verified_recovery(harness)

    if isinstance(
        captured.value,
        ExecutionSafetyError,
    ):
        assert captured.value.code == expected_message

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.session.flush.assert_not_called()
    harness.session.add.assert_not_called()
    harness.session.delete.assert_not_called()
    harness.session.execute.assert_not_called()

    assert_repository_transaction_ownership(harness)


@pytest.mark.parametrize(
    "completion_offset",
    [
        timedelta(seconds=2),
        timedelta(seconds=10),
    ],
)
def test_prepare_verified_recovery_is_read_only(
    recovery_finalization_harness,
    completion_offset,
):
    harness = recovery_finalization_harness

    evidence = harness.recovery_evidence

    completed_at = VERIFICATION_AT + completion_offset

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    expected_result = {
        "status": "verified",
        "evidence": {
            "fault": evidence.fault.model_dump(
                mode="json",
            ),
            "evaluation_time": (evidence.evaluation_time.isoformat()),
            "scraped_at": (evidence.scraped_at.isoformat()),
            "target_instance": evidence.target_instance,
            "minimum_sample_count": (evidence.minimum_sample_count),
            "health_endpoint_ok": True,
            "availability": evidence.availability,
            "request_rate": evidence.request_rate,
            "error_rate_percent": (evidence.error_rate_percent),
            "p95_latency_seconds": (evidence.p95_latency_seconds),
        },
    }

    def read_preparation_clock():
        assert_finalization_records_loaded(harness)

        assert (
            snapshot_record(
                harness.execution,
            )
            == original_execution
        )

        harness.session.flush.assert_not_called()

        return completed_at

    harness.clock.side_effect = read_preparation_clock

    result = prepare_verified_recovery(harness)

    assert result == expected_result

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert_finalization_records_loaded(harness)

    harness.clock.assert_called_once_with()

    harness.session.flush.assert_not_called()

    harness.session.add.assert_not_called()

    harness.session.delete.assert_not_called()

    assert_repository_transaction_ownership(harness)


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
def test_finalization_rejects_nonpending_execution(
    recovery_finalization_harness,
    status,
):
    harness = recovery_finalization_harness

    harness.execution.status = status

    assert_finalization_rejected(
        harness,
        expected_exception=ExecutionConflictError,
        expected_message=("Execution is not pending recovery"),
    )

    harness.session.get.assert_called_once_with(
        RemediationExecution,
        harness.execution.id,
        with_for_update=True,
        populate_existing=True,
    )

    harness.clock.assert_not_called()


def test_finalization_rejects_missing_execution(
    recovery_finalization_harness,
):
    harness = recovery_finalization_harness

    harness.session.get.side_effect = None

    harness.session.get.return_value = None

    assert_finalization_rejected(
        harness,
        expected_exception=LookupError,
        expected_message="Execution not found",
    )

    harness.clock.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        (
            "missing_intent",
            "invalid_recovery_context",
        ),
        (
            "invalid_persisted_context",
            "invalid_recovery_context",
        ),
        (
            "changed_persisted_context",
            "recovery_context_changed",
        ),
        (
            "incorrect_execution_identity",
            "recovery_context_changed",
        ),
        (
            "invalid_expected_context",
            "invalid_recovery_context",
        ),
    ],
)
def test_finalization_rejects_context_mismatch(
    recovery_finalization_harness,
    scenario,
    expected_error,
):
    harness = recovery_finalization_harness

    if scenario == "missing_intent":
        harness.session.get.side_effect = [
            harness.execution,
            None,
        ]

    elif scenario == "invalid_persisted_context":
        harness.intent.evidence_snapshot["minimum_sample_count"] = 0

    elif scenario == "changed_persisted_context":
        harness.intent.evidence_snapshot["request_rate"] = 6.0

    elif scenario == "incorrect_execution_identity":
        harness.context = replace(
            harness.context,
            execution_id=uuid4(),
        )

    else:
        harness.context = None

    assert_finalization_rejected(
        harness,
        expected_exception=ExecutionSafetyError,
        expected_message=expected_error,
    )

    harness.clock.assert_not_called()


@pytest.mark.parametrize(
    "evidence",
    [
        None,
        {"status": "verified"},
    ],
)
def test_finalization_rejects_invalid_evidence_type(
    recovery_finalization_harness,
    evidence,
):
    harness = recovery_finalization_harness

    harness.recovery_evidence = evidence

    assert_finalization_rejected(
        harness,
        expected_exception=ExecutionSafetyError,
        expected_message="invalid_recovery_evidence",
    )


@pytest.mark.parametrize(
    ("field", "value", "expected_error"),
    [
        (
            "target_instance",
            "different-target:8000",
            "recovery_target_mismatch",
        ),
        (
            "health_endpoint_ok",
            False,
            "recovery_health_check_failed",
        ),
        (
            "availability",
            0.0,
            "recovery_target_unavailable",
        ),
        (
            "request_rate",
            0.19,
            "insufficient_recovery_traffic",
        ),
        (
            "error_rate_percent",
            10.0,
            "recovery_error_rate_elevated",
        ),
        (
            "p95_latency_seconds",
            0.5,
            "recovery_latency_elevated",
        ),
        (
            "minimum_sample_count",
            7,
            "recovery_window_incomplete",
        ),
        (
            "request_rate",
            float("inf"),
            "invalid_recovery_metrics",
        ),
        (
            "evaluation_time",
            VERIFICATION_AT.replace(tzinfo=None),
            "invalid_recovery_timestamp",
        ),
        (
            "evaluation_time",
            VERIFICATION_COMPLETED_AT + timedelta(seconds=1),
            "invalid_recovery_timestamp",
        ),
        (
            "scraped_at",
            VERIFICATION_AT + timedelta(seconds=1),
            "invalid_recovery_timestamp",
        ),
        (
            "scraped_at",
            VERIFICATION_COMPLETED_AT - timedelta(seconds=16),
            "recovery_evidence_expired",
        ),
    ],
)
def test_finalization_revalidates_recovery_evidence(
    recovery_finalization_harness,
    field,
    value,
    expected_error,
):
    harness = recovery_finalization_harness

    harness.recovery_evidence = replace(
        harness.recovery_evidence,
        **{field: value},
    )

    assert_finalization_rejected(
        harness,
        expected_exception=ExecutionSafetyError,
        expected_message=expected_error,
    )

    assert_finalization_records_loaded(harness)


def test_finalization_rejects_changed_fault_identity(
    recovery_finalization_harness,
):
    harness = recovery_finalization_harness

    fault = harness.recovery_evidence.fault

    changed_fault = fault.model_copy(
        update={
            "generation": fault.generation + 1,
        },
    )

    harness.recovery_evidence = replace(
        harness.recovery_evidence,
        fault=changed_fault,
    )

    assert_finalization_rejected(
        harness,
        expected_exception=ExecutionSafetyError,
        expected_message=("recovery_fault_state_changed"),
    )


def test_finalization_enforces_local_receipt_window(
    recovery_finalization_harness,
):
    harness = recovery_finalization_harness

    early_evaluation_at = VERIFICATION_AT - timedelta(milliseconds=500)

    assert (
        early_evaluation_at - harness.context.acknowledged_fault.changed_at
    ) >= timedelta(seconds=75)

    assert early_evaluation_at < harness.context.earliest_verification_at

    harness.recovery_evidence = replace(
        harness.recovery_evidence,
        evaluation_time=early_evaluation_at,
        scraped_at=(early_evaluation_at - timedelta(seconds=5)),
    )

    assert_finalization_rejected(
        harness,
        expected_exception=ExecutionSafetyError,
        expected_message="recovery_window_incomplete",
    )


@pytest.mark.parametrize(
    "completed_at",
    [
        None,
        "2026-12-05T07:31:20Z",
        VERIFICATION_COMPLETED_AT.replace(
            tzinfo=None,
        ),
        VERIFICATION_AT - timedelta(microseconds=1),
    ],
)
def test_finalization_rejects_invalid_clock(
    recovery_finalization_harness,
    completed_at,
):
    harness = recovery_finalization_harness

    harness.clock.return_value = completed_at

    assert_finalization_rejected(
        harness,
        expected_exception=ExecutionSafetyError,
        expected_message="invalid_recovery_timestamp",
    )

    assert_finalization_records_loaded(harness)

    harness.clock.assert_called_once_with()


def test_finalization_propagates_clock_failure(
    recovery_finalization_harness,
):
    harness = recovery_finalization_harness

    def fail_clock():
        assert_finalization_records_loaded(harness)

        raise RuntimeError("Synthetic finalization clock failure")

    harness.clock.side_effect = fail_clock

    assert_finalization_rejected(
        harness,
        expected_exception=RuntimeError,
        expected_message=("Synthetic finalization clock failure"),
    )


def test_recovery_preparation_does_not_flush(
    recovery_finalization_harness,
):
    harness = recovery_finalization_harness

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    harness.session.flush.side_effect = SQLAlchemyError(
        "Unexpected recovery preparation flush",
    )

    result = prepare_verified_recovery(harness)

    assert result["status"] == "verified"

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert_finalization_records_loaded(harness)

    harness.clock.assert_called_once_with()

    harness.session.flush.assert_not_called()

    harness.session.add.assert_not_called()

    harness.session.delete.assert_not_called()

    assert_repository_transaction_ownership(harness)


@pytest.mark.parametrize(
    "include_acknowledgement",
    [False, True],
)
def test_generic_action_recording_rejects_successful_reset(
    recovery_finalization_harness,
    include_acknowledgement,
):
    harness = recovery_finalization_harness

    reset_result = deepcopy(
        harness.execution.action_results[-1],
    )

    harness.execution.status = "running"

    harness.execution.acknowledgement_received_at = None

    harness.execution.action_results = harness.execution.action_results[:-1]

    if not include_acknowledgement:
        reset_result.pop("details")

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ValueError,
        match="Successful reset requires acknowledgement persistence",
    ):
        harness.repository.record_action_result(
            harness.execution.id,
            action_index=2,
            result=reset_result,
        )

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.session.get.assert_called_once_with(
        RemediationExecution,
        harness.execution.id,
        with_for_update=True,
        populate_existing=True,
    )

    harness.session.flush.assert_not_called()

    assert_repository_transaction_ownership(harness)


@pytest.mark.parametrize(
    ("status", "error_code"),
    [
        ("failed", "reset_rejected"),
        ("blocked", "fault_state_changed"),
        ("indeterminate", "reset_outcome_unknown"),
    ],
)
def test_generic_action_recording_preserves_unsuccessful_reset(
    recovery_finalization_harness,
    status,
    error_code,
):
    harness = recovery_finalization_harness

    harness.execution.status = "running"

    harness.execution.acknowledgement_received_at = None

    harness.execution.action_results = harness.execution.action_results[:-1]

    result = {
        "action": "reset_demo_fault",
        "status": status,
        "error_code": error_code,
        "details": {
            "service_name": "demo-api",
            "before": (
                harness.context.reset_evidence.fault.model_dump(
                    mode="json",
                )
            ),
        },
    }

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    expected_execution = {
        **original_execution,
        "action_results": [
            *original_execution["action_results"],
            deepcopy(result),
        ],
    }

    harness.repository.record_action_result(
        harness.execution.id,
        action_index=2,
        result=result,
    )

    assert (
        snapshot_record(
            harness.execution,
        )
        == expected_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert harness.execution.status == "running"

    assert harness.execution.acknowledgement_received_at is None

    assert harness.execution.verification_result is None

    assert harness.execution.action_results[-1] is not result

    harness.session.get.assert_called_once_with(
        RemediationExecution,
        harness.execution.id,
        with_for_update=True,
        populate_existing=True,
    )

    harness.session.flush.assert_called_once_with()

    assert_repository_transaction_ownership(harness)


@pytest.mark.parametrize(
    "execution_status",
    [
        "running",
        "pending_recovery",
    ],
)
@pytest.mark.parametrize(
    "include_evidence",
    [False, True],
)
def test_generic_finish_rejects_state_changing_success(
    recovery_finalization_harness,
    execution_status,
    include_evidence,
):
    harness = recovery_finalization_harness

    harness.execution.status = execution_status

    if execution_status == "running":
        harness.execution.acknowledgement_received_at = None

    evidence = harness.recovery_evidence

    verification_result = {
        "status": "verified",
    }

    if include_evidence:
        verification_result["evidence"] = {
            "fault": evidence.fault.model_dump(
                mode="json",
            ),
            "evaluation_time": (evidence.evaluation_time.isoformat()),
            "scraped_at": evidence.scraped_at.isoformat(),
            "target_instance": evidence.target_instance,
            "minimum_sample_count": (evidence.minimum_sample_count),
            "health_endpoint_ok": (evidence.health_endpoint_ok),
            "availability": evidence.availability,
            "request_rate": evidence.request_rate,
            "error_rate_percent": (evidence.error_rate_percent),
            "p95_latency_seconds": (evidence.p95_latency_seconds),
        }

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ValueError,
        match=("State-changing execution requires specialized recovery finalization"),
    ):
        harness.repository.finish(
            harness.execution.id,
            status="succeeded",
            finished_at=VERIFICATION_COMPLETED_AT,
            verification_result=verification_result,
        )

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.session.get.assert_called_once_with(
        RemediationExecution,
        harness.execution.id,
        with_for_update=True,
        populate_existing=True,
    )

    harness.session.flush.assert_not_called()

    assert_repository_transaction_ownership(harness)


@pytest.fixture
def recovery_completion_harness(
    successful_settlement_harness,
):
    source = successful_settlement_harness

    sessions = [Mock(spec=Session) for _ in range(3)]

    executions = [
        RemediationExecution(
            **snapshot_record(source.execution),
        )
        for _ in sessions
    ]

    intents = [
        RemediationResetIntent(
            **snapshot_record(source.intent),
        )
        for _ in sessions
    ]

    attempts = [None, None, None]

    def configure_session(index):
        session = sessions[index]

        def load_record(model, identity, **kwargs):
            assert identity == source.execution.id

            if model is RemediationExecution:
                assert kwargs == {
                    "with_for_update": True,
                    "populate_existing": True,
                }

                return executions[index]

            assert model is RemediationResetIntent

            assert kwargs == {
                "populate_existing": True,
            }

            return intents[index]

        session.get.side_effect = load_record

        session.scalars.return_value.all.return_value = []

    for index in range(len(sessions)):
        configure_session(index)

    def commit_reservation():
        sessions[0].flush.assert_called_once_with()

        attempt = sessions[0].add.call_args.args[0]

        assert attempt.status == "running"

        attempts[0] = attempt

        for index in (1, 2):
            attempts[index] = RemediationRecoveryAttempt(
                **snapshot_record(attempt),
            )

            sessions[index].scalars.return_value.all.return_value = [
                attempts[index],
            ]

    sessions[0].commit.side_effect = commit_reservation

    started_at = source.claim.started_at

    completed_at = started_at + timedelta(seconds=3)

    finished_at = started_at + timedelta(seconds=5)

    clock = Mock(
        side_effect=[
            started_at,
            completed_at,
            finished_at,
            finished_at + timedelta(seconds=1),
        ],
    )

    factory = Mock(
        side_effect=sessions,
    )

    dispatcher = Mock(spec=ActionDispatcher)

    service = ExecutionService(
        session_factory=factory,
        dispatcher=dispatcher,
        clock=clock,
    )

    harness = SimpleNamespace(
        service=service,
        execution_id=source.execution.id,
        context=source.context,
        sessions=sessions,
        executions=executions,
        intents=intents,
        attempts=attempts,
        factory=factory,
        dispatcher=dispatcher,
        clock=clock,
        evidence=source.evidence,
        started_at=started_at,
        completed_at=completed_at,
        finished_at=finished_at,
    )

    def verify_without_transaction(**kwargs):
        sessions[0].commit.assert_called_once_with()

        sessions[0].close.assert_called_once_with()

        assert factory.call_count == 1

        assert kwargs == {
            "reset_evidence": (source.context.reset_evidence),
            "acknowledged_fault": (source.context.acknowledged_fault),
            "acknowledgement_received_at": (source.context.acknowledgement_received_at),
            "clock": clock,
        }

        return harness.evidence

    dispatcher.verify_recovery.side_effect = verify_without_transaction

    original_execution = snapshot_record(
        executions[0],
    )

    original_intents = [snapshot_record(intent) for intent in intents]

    yield harness

    dispatcher.execute.assert_not_called()

    dispatcher.get_fault_state.assert_not_called()

    dispatcher.collect_reset_evidence.assert_not_called()

    assert (
        snapshot_record(
            executions[0],
        )
        == original_execution
    )

    assert (
        snapshot_record(
            intents[0],
        )
        == original_intents[0]
    )


def complete_recovery(harness):
    return harness.service.complete_recovery(
        execution_id=harness.execution_id,
    )


def assert_completion_reservation_committed(harness):
    reservation = harness.sessions[0]

    reservation.commit.assert_called_once_with()

    reservation.close.assert_called_once_with()

    reservation.rollback.assert_not_called()

    assert harness.attempts[0].status == "running"

    assert harness.attempts[0].finished_at is None


def test_complete_recovery_commits_validated_success(
    recovery_completion_harness,
):
    harness = recovery_completion_harness

    settlement = harness.sessions[1]

    original_execution = snapshot_record(
        harness.executions[1],
    )

    original_intent = snapshot_record(
        harness.intents[1],
    )

    assert complete_recovery(harness) == "succeeded"

    assert_completion_reservation_committed(harness)

    harness.dispatcher.verify_recovery.assert_called_once()

    execution = harness.executions[1]

    attempt = harness.attempts[1]

    assert execution.status == "succeeded"

    assert execution.finished_at == harness.finished_at

    assert execution.error_code is None

    assert execution.verification_result["status"] == "verified"

    assert execution.verification_result["evidence"]["fault"] == (
        harness.evidence.fault.model_dump(mode="json")
    )

    assert execution.action_results == (original_execution["action_results"])

    assert execution.started_at == (original_execution["started_at"])

    assert (
        execution.acknowledgement_received_at
        == (original_execution["acknowledgement_received_at"])
    )

    assert attempt.status == "succeeded"

    assert attempt.finished_at == harness.finished_at

    assert attempt.error_code is None

    assert attempt.claim_token == (harness.attempts[0].claim_token)

    assert (
        snapshot_record(
            harness.intents[1],
        )
        == original_intent
    )

    assert settlement.flush.call_count == 2

    settlement.commit.assert_called_once_with()

    settlement.close.assert_called_once_with()

    settlement.rollback.assert_not_called()

    assert harness.factory.call_count == 2

    assert harness.clock.call_count == 3

    assert harness.sessions[2].mock_calls == []


def test_complete_recovery_waits_for_observation_window(
    recovery_completion_harness,
):
    harness = recovery_completion_harness

    harness.clock.side_effect = [
        harness.context.earliest_verification_at - timedelta(microseconds=1),
    ]

    assert complete_recovery(harness) == ("waiting_for_window")

    harness.sessions[0].add.assert_not_called()

    harness.sessions[0].flush.assert_not_called()

    harness.sessions[0].commit.assert_not_called()

    harness.sessions[0].close.assert_called_once_with()

    assert harness.factory.call_count == 1

    assert harness.dispatcher.mock_calls == []


def test_complete_recovery_settles_verification_failure(
    recovery_completion_harness,
):
    harness = recovery_completion_harness

    harness.dispatcher.verify_recovery.side_effect = ExecutionSafetyError(
        "recovery_fault_state_changed",
    )

    harness.clock.side_effect = [
        harness.started_at,
        harness.finished_at,
    ]

    assert complete_recovery(harness) == "indeterminate"

    assert_completion_reservation_committed(harness)

    assert harness.executions[1].status == "indeterminate"

    assert harness.attempts[1].status == "indeterminate"

    assert harness.attempts[1].error_code == ("recovery_fault_state_changed")

    assert harness.executions[1].error_code == (harness.attempts[1].error_code)

    harness.sessions[1].flush.assert_called_once_with()

    harness.sessions[1].commit.assert_called_once_with()

    harness.sessions[1].close.assert_called_once_with()

    assert harness.factory.call_count == 2

    harness.dispatcher.verify_recovery.assert_called_once()


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_returned_evidence",
        "expired_evidence",
    ],
)
def test_complete_recovery_settles_rejected_evidence(
    recovery_completion_harness,
    scenario,
):
    harness = recovery_completion_harness

    if scenario == "invalid_returned_evidence":
        harness.evidence = replace(
            harness.evidence,
            error_rate_percent=10.0,
        )

        expected_error = "recovery_error_rate_elevated"

    else:
        finalized_at = harness.evidence.scraped_at + timedelta(
            seconds=15,
            microseconds=1,
        )

        harness.clock.side_effect = [
            harness.started_at,
            harness.completed_at,
            finalized_at,
            finalized_at + timedelta(seconds=1),
        ]

        expected_error = "recovery_evidence_expired"

    original_execution = snapshot_record(
        harness.executions[1],
    )

    assert complete_recovery(harness) == "retry"

    assert_completion_reservation_committed(harness)

    assert (
        snapshot_record(
            harness.executions[1],
        )
        == original_execution
    )

    assert harness.attempts[1].status == "running"

    harness.sessions[1].flush.assert_not_called()

    harness.sessions[1].commit.assert_not_called()

    harness.sessions[1].rollback.assert_called_once_with()

    harness.sessions[1].close.assert_called_once_with()

    assert harness.executions[2].status == "pending_recovery"

    assert harness.attempts[2].status == "retry"

    assert harness.attempts[2].error_code == expected_error

    harness.sessions[2].flush.assert_called_once_with()

    harness.sessions[2].commit.assert_called_once_with()

    harness.sessions[2].close.assert_called_once_with()

    assert harness.factory.call_count == 3

    harness.dispatcher.verify_recovery.assert_called_once()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        (
            "changed_context",
            "recovery_claim_mismatch",
        ),
        (
            "already_finalized",
            "execution_not_pending_recovery",
        ),
    ],
)
def test_complete_recovery_rejects_invalid_finalization(
    recovery_completion_harness,
    scenario,
    expected_error,
):
    harness = recovery_completion_harness

    if scenario == "changed_context":
        harness.intents[1].evidence_snapshot["request_rate"] = 6.0

    else:
        harness.executions[1].status = "succeeded"

    original_execution = snapshot_record(
        harness.executions[1],
    )

    original_intent = snapshot_record(
        harness.intents[1],
    )

    with pytest.raises(
        ExecutionSafetyError,
        match=expected_error,
    ):
        complete_recovery(harness)

    assert_completion_reservation_committed(harness)

    assert (
        snapshot_record(
            harness.executions[1],
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intents[1],
        )
        == original_intent
    )

    assert harness.attempts[1].status == "running"

    harness.sessions[1].flush.assert_not_called()

    harness.sessions[1].commit.assert_not_called()

    harness.sessions[1].rollback.assert_called_once_with()

    harness.sessions[1].close.assert_called_once_with()

    assert harness.factory.call_count == 2


@pytest.mark.parametrize(
    "clock_problem",
    [
        "missing",
        "naive",
        "regression",
    ],
)
def test_complete_recovery_rejects_invalid_finalization_clock(
    recovery_completion_harness,
    clock_problem,
):
    harness = recovery_completion_harness

    if clock_problem == "missing":
        finalized_at = None

    elif clock_problem == "naive":
        finalized_at = harness.finished_at.replace(
            tzinfo=None,
        )

    else:
        finalized_at = harness.completed_at - timedelta(microseconds=1)

    harness.clock.side_effect = [
        harness.started_at,
        harness.completed_at,
        finalized_at,
    ]

    original_execution = snapshot_record(
        harness.executions[1],
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_timestamp",
    ):
        complete_recovery(harness)

    assert_completion_reservation_committed(harness)

    assert (
        snapshot_record(
            harness.executions[1],
        )
        == original_execution
    )

    assert harness.attempts[1].status == "running"

    harness.sessions[1].flush.assert_not_called()

    harness.sessions[1].commit.assert_not_called()

    harness.sessions[1].rollback.assert_called_once_with()

    harness.sessions[1].close.assert_called_once_with()

    assert harness.factory.call_count == 2

    assert harness.clock.call_count == 3


@pytest.mark.parametrize(
    "failed_operation",
    [
        "get",
        "flush",
        "second_flush",
        "commit",
    ],
)
def test_complete_recovery_propagates_transaction_failure(
    recovery_completion_harness,
    failed_operation,
):
    harness = recovery_completion_harness

    settlement = harness.sessions[1]

    error = SQLAlchemyError(
        "Synthetic recovery completion transaction failure",
    )

    if failed_operation == "second_flush":
        settlement.flush.side_effect = [
            None,
            error,
        ]

    else:
        getattr(
            settlement,
            failed_operation,
        ).side_effect = error

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic recovery completion transaction failure",
    ) as captured:
        complete_recovery(harness)

    assert captured.value is error

    assert_completion_reservation_committed(harness)

    if failed_operation == "get":
        settlement.flush.assert_not_called()

    elif failed_operation == "flush":
        settlement.flush.assert_called_once_with()

    else:
        assert settlement.flush.call_count == 2

    if failed_operation == "commit":
        settlement.commit.assert_called_once_with()

    else:
        settlement.commit.assert_not_called()

    settlement.rollback.assert_called_once_with()

    settlement.close.assert_called_once_with()

    assert harness.factory.call_count == 2

    harness.dispatcher.verify_recovery.assert_called_once()

    assert harness.sessions[2].mock_calls == []


@pytest.fixture
def recovery_reservation_harness(
    execution,
    intent,
):
    session = Mock(spec=Session)

    def get_record(model, identity, **kwargs):
        assert identity == execution.id

        if model is RemediationExecution:
            assert kwargs == {
                "with_for_update": True,
                "populate_existing": True,
            }

            return execution

        if model is RemediationResetIntent:
            assert kwargs == {
                "populate_existing": True,
            }

            return intent

        raise AssertionError(f"Unexpected model: {model}")

    session.get.side_effect = get_record

    session.scalars.return_value.all.return_value = []

    context = reconstruct(execution, intent)

    clock = Mock(
        return_value=(context.recovery_started_at + timedelta(seconds=75)),
    )

    repository = RecoveryAttemptRepository(
        session,
    )

    return SimpleNamespace(
        session=session,
        execution=execution,
        intent=intent,
        context=context,
        clock=clock,
        repository=repository,
    )


def make_historical_recovery_attempt(
    harness,
    *,
    attempt_number=1,
    started_offset=75,
    finished_offset=80,
    status="retry",
    error_code="recovery_health_check_failed",
):
    started_at = harness.context.recovery_started_at + timedelta(seconds=started_offset)

    finished_at = (
        None
        if finished_offset is None
        else harness.context.recovery_started_at + timedelta(seconds=finished_offset)
    )

    return RemediationRecoveryAttempt(
        execution_id=harness.execution.id,
        attempt_number=attempt_number,
        claim_token=uuid4(),
        status=status,
        started_at=started_at,
        lease_expires_at=(started_at + timedelta(seconds=60)),
        finished_at=finished_at,
        error_code=error_code,
    )


def assert_no_recovery_reservation(harness):
    harness.session.add.assert_not_called()

    harness.session.flush.assert_not_called()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()

    harness.session.delete.assert_not_called()


def assert_recovery_reservation_rejected(
    harness,
    error_code,
):
    with pytest.raises(
        ExecutionSafetyError,
        match=error_code,
    ) as captured:
        harness.repository.reserve(
            harness.execution.id,
            clock=harness.clock,
        )

    assert captured.value.code == error_code

    assert_no_recovery_reservation(harness)


def assert_reserved_recovery_attempt(
    harness,
    *,
    attempt_number,
    expected_lease_expiry,
):
    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    claim = harness.repository.reserve(
        harness.execution.id,
        clock=harness.clock,
    )

    assert isinstance(claim, RecoveryClaim)

    assert claim.context == harness.context

    assert claim.attempt_number == attempt_number

    assert isinstance(claim.claim_token, UUID)

    assert claim.started_at == (harness.clock.return_value)

    assert claim.lease_expires_at == (expected_lease_expiry)

    harness.session.add.assert_called_once()

    attempt = harness.session.add.call_args.args[0]

    assert isinstance(
        attempt,
        RemediationRecoveryAttempt,
    )

    assert attempt.execution_id == (harness.execution.id)

    assert attempt.attempt_number == (claim.attempt_number)

    assert attempt.claim_token == claim.claim_token

    assert attempt.status == "running"

    assert attempt.started_at == claim.started_at

    assert attempt.lease_expires_at == (claim.lease_expires_at)

    assert attempt.finished_at is None

    assert attempt.error_code is None

    harness.session.flush.assert_called_once_with()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()

    harness.session.delete.assert_not_called()

    harness.clock.assert_called_once_with()

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    with pytest.raises(FrozenInstanceError):
        claim.attempt_number = 99

    return claim


def test_reserves_first_recovery_attempt(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    assert_reserved_recovery_attempt(
        harness,
        attempt_number=1,
        expected_lease_expiry=(harness.clock.return_value + timedelta(seconds=60)),
    )

    harness.session.get.assert_has_calls(
        [
            call(
                RemediationExecution,
                harness.execution.id,
                with_for_update=True,
                populate_existing=True,
            ),
            call(
                RemediationResetIntent,
                harness.execution.id,
                populate_existing=True,
            ),
        ]
    )

    harness.session.scalars.assert_called_once()


def test_recovery_reservation_reads_clock_after_lock(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    def read_clock():
        harness.session.get.assert_has_calls(
            [
                call(
                    RemediationExecution,
                    harness.execution.id,
                    with_for_update=True,
                    populate_existing=True,
                ),
                call(
                    RemediationResetIntent,
                    harness.execution.id,
                    populate_existing=True,
                ),
            ]
        )

        harness.session.scalars.assert_called_once()

        return harness.clock.return_value

    harness.clock.side_effect = read_clock

    assert_reserved_recovery_attempt(
        harness,
        attempt_number=1,
        expected_lease_expiry=(harness.clock.return_value + timedelta(seconds=60)),
    )


def test_recovery_reservation_caps_lease_at_deadline(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    harness.clock.return_value = harness.context.recovery_started_at + timedelta(
        seconds=290
    )

    assert_reserved_recovery_attempt(
        harness,
        attempt_number=1,
        expected_lease_expiry=(
            harness.context.recovery_started_at + timedelta(minutes=5)
        ),
    )


@pytest.mark.parametrize(
    ("elapsed", "error_code"),
    [
        (0, "recovery_window_incomplete"),
        (74, "recovery_window_incomplete"),
        (300, "recovery_deadline_exceeded"),
        (301, "recovery_deadline_exceeded"),
    ],
)
def test_recovery_reservation_enforces_schedule(
    recovery_reservation_harness,
    elapsed,
    error_code,
):
    harness = recovery_reservation_harness

    harness.clock.return_value = harness.context.recovery_started_at + timedelta(
        seconds=elapsed
    )

    assert_recovery_reservation_rejected(
        harness,
        error_code,
    )


@pytest.mark.parametrize(
    ("status", "error_code"),
    [
        (
            "retry",
            "recovery_health_check_failed",
        ),
        (
            "interrupted",
            "recovery_attempt_interrupted",
        ),
    ],
)
def test_reserves_next_recovery_attempt(
    recovery_reservation_harness,
    status,
    error_code,
):
    harness = recovery_reservation_harness

    previous = make_historical_recovery_attempt(
        harness,
        status=status,
        error_code=error_code,
        finished_offset=(80 if status == "retry" else 135),
    )

    original = snapshot_record(previous)

    harness.session.scalars.return_value.all.return_value = [
        previous,
    ]

    harness.clock.return_value = previous.finished_at + timedelta(seconds=30)

    claim = assert_reserved_recovery_attempt(
        harness,
        attempt_number=2,
        expected_lease_expiry=(harness.clock.return_value + timedelta(seconds=60)),
    )

    assert claim.claim_token != previous.claim_token

    assert snapshot_record(previous) == original


def test_recovery_reservation_enforces_retry_cooldown(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    previous = make_historical_recovery_attempt(
        harness,
    )

    harness.session.scalars.return_value.all.return_value = [
        previous,
    ]

    harness.clock.return_value = (
        previous.finished_at + timedelta(seconds=30) - timedelta(microseconds=1)
    )

    assert_recovery_reservation_rejected(
        harness,
        "recovery_retry_not_due",
    )


def test_recovery_reservation_enforces_attempt_budget(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    attempts = [
        make_historical_recovery_attempt(
            harness,
            attempt_number=number,
            started_offset=75 + (number - 1) * 35,
            finished_offset=80 + (number - 1) * 35,
        )
        for number in range(1, 6)
    ]

    harness.session.scalars.return_value.all.return_value = attempts

    harness.clock.return_value = harness.context.recovery_started_at + timedelta(
        seconds=250
    )

    assert_recovery_reservation_rejected(
        harness,
        "recovery_attempts_exhausted",
    )


@pytest.mark.parametrize(
    ("elapsed", "error_code"),
    [
        (
            90,
            "recovery_attempt_in_progress",
        ),
        (
            134,
            "recovery_attempt_in_progress",
        ),
        (
            135,
            "recovery_attempt_lease_expired",
        ),
        (
            300,
            "recovery_attempt_lease_expired",
        ),
    ],
)
def test_recovery_reservation_protects_existing_claim(
    recovery_reservation_harness,
    elapsed,
    error_code,
):
    harness = recovery_reservation_harness

    previous = make_historical_recovery_attempt(
        harness,
        status="running",
        finished_offset=None,
        error_code=None,
    )

    original = snapshot_record(previous)

    harness.session.scalars.return_value.all.return_value = [
        previous,
    ]

    harness.clock.return_value = harness.context.recovery_started_at + timedelta(
        seconds=elapsed
    )

    assert_recovery_reservation_rejected(
        harness,
        error_code,
    )

    assert snapshot_record(previous) == original


@pytest.mark.parametrize(
    ("status", "error_code"),
    [
        ("succeeded", None),
        (
            "indeterminate",
            "recovery_fault_state_changed",
        ),
        (
            "manual_review",
            "invalid_recovery_evidence",
        ),
    ],
)
def test_recovery_reservation_rejects_terminal_history(
    recovery_reservation_harness,
    status,
    error_code,
):
    harness = recovery_reservation_harness

    previous = make_historical_recovery_attempt(
        harness,
        status=status,
        error_code=error_code,
    )

    harness.session.scalars.return_value.all.return_value = [
        previous,
    ]

    harness.clock.return_value = previous.finished_at + timedelta(seconds=30)

    assert_recovery_reservation_rejected(
        harness,
        "recovery_attempt_history_terminal",
    )


@pytest.mark.parametrize(
    "history_problem",
    [
        "nonsequential_number",
        "wrong_execution",
        "premature_start",
        "invalid_lease",
        "finish_before_start",
        "finish_in_future",
        "duplicate_claim_token",
        "cooldown_violation",
        "retry_with_definitive_error",
    ],
)
def test_recovery_reservation_rejects_invalid_history(
    recovery_reservation_harness,
    history_problem,
):
    harness = recovery_reservation_harness

    previous = make_historical_recovery_attempt(
        harness,
    )

    attempts = [previous]

    if history_problem == "nonsequential_number":
        previous.attempt_number = 2

    elif history_problem == "wrong_execution":
        previous.execution_id = uuid4()

    elif history_problem == "premature_start":
        previous.started_at -= timedelta(seconds=1)

    elif history_problem == "invalid_lease":
        previous.lease_expires_at = previous.started_at

    elif history_problem == "finish_before_start":
        previous.finished_at = previous.started_at - timedelta(seconds=1)

    elif history_problem == "finish_in_future":
        previous.finished_at = harness.context.recovery_started_at + timedelta(
            seconds=250
        )

    elif history_problem == "duplicate_claim_token":
        second = make_historical_recovery_attempt(
            harness,
            attempt_number=2,
            started_offset=110,
            finished_offset=115,
        )

        second.claim_token = previous.claim_token

        attempts.append(second)

    elif history_problem == "cooldown_violation":
        second = make_historical_recovery_attempt(
            harness,
            attempt_number=2,
            started_offset=109,
            finished_offset=114,
        )

        attempts.append(second)

    else:
        previous.error_code = "recovery_fault_state_changed"

    harness.session.scalars.return_value.all.return_value = attempts

    harness.clock.return_value = harness.context.recovery_started_at + timedelta(
        seconds=200
    )

    assert_recovery_reservation_rejected(
        harness,
        "invalid_recovery_attempt_history",
    )


def test_recovery_reservation_rejects_missing_execution(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    harness.session.get.side_effect = None

    harness.session.get.return_value = None

    with pytest.raises(
        LookupError,
        match="Execution not found",
    ):
        harness.repository.reserve(
            harness.execution.id,
            clock=harness.clock,
        )

    harness.session.scalars.assert_not_called()

    harness.clock.assert_not_called()

    assert_no_recovery_reservation(harness)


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
def test_recovery_reservation_rejects_ineligible_execution(
    recovery_reservation_harness,
    status,
):
    harness = recovery_reservation_harness

    harness.execution.status = status

    assert_recovery_reservation_rejected(
        harness,
        "execution_not_pending_recovery",
    )

    harness.session.scalars.assert_not_called()

    harness.clock.assert_not_called()


def test_recovery_reservation_rejects_invalid_context(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    harness.intent.fault_generation = 999

    assert_recovery_reservation_rejected(
        harness,
        "invalid_recovery_context",
    )

    harness.session.scalars.assert_not_called()

    harness.clock.assert_not_called()


@pytest.mark.parametrize(
    "invalid_timestamp",
    [
        None,
        "2026-12-05T07:31:30Z",
        NOW.replace(tzinfo=None),
        NOW - timedelta(minutes=1),
    ],
)
def test_recovery_reservation_rejects_invalid_clock(
    recovery_reservation_harness,
    invalid_timestamp,
):
    harness = recovery_reservation_harness

    harness.clock.return_value = invalid_timestamp

    assert_recovery_reservation_rejected(
        harness,
        "invalid_recovery_timestamp",
    )


def test_recovery_reservation_propagates_flush_failure(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    harness.session.flush.side_effect = SQLAlchemyError("Synthetic flush failure")

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic flush failure",
    ):
        harness.repository.reserve(
            harness.execution.id,
            clock=harness.clock,
        )

    harness.session.add.assert_called_once()

    harness.session.flush.assert_called_once()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()


@pytest.fixture
def recovery_settlement_harness(
    recovery_reservation_harness,
):
    harness = recovery_reservation_harness

    attempt = make_historical_recovery_attempt(
        harness,
        status="running",
        finished_offset=None,
        error_code=None,
    )

    harness.session.scalars.return_value.all.return_value = [
        attempt,
    ]

    harness.clock.return_value = attempt.started_at + timedelta(seconds=5)

    harness.attempt = attempt

    harness.claim = RecoveryClaim(
        context=harness.context,
        attempt_number=attempt.attempt_number,
        claim_token=attempt.claim_token,
        started_at=attempt.started_at,
        lease_expires_at=attempt.lease_expires_at,
    )

    return harness


@pytest.mark.parametrize(
    (
        "error_code",
        "expected_status",
        "persisted_error",
    ),
    [
        (
            "recovery_health_check_failed",
            "retry",
            "recovery_health_check_failed",
        ),
        (
            "scrape_query_failed",
            "retry",
            "scrape_query_failed",
        ),
        (
            "recovery_fault_state_changed",
            "indeterminate",
            "recovery_fault_state_changed",
        ),
        (
            "scrape_target_mismatch",
            "indeterminate",
            "scrape_target_mismatch",
        ),
        (
            "invalid_recovery_metrics",
            "manual_review",
            "invalid_recovery_metrics",
        ),
        (
            "unexpected_sensitive_error",
            "manual_review",
            "unclassified_recovery_failure",
        ),
        (
            None,
            "manual_review",
            "unclassified_recovery_failure",
        ),
        (
            {"error": "sensitive details"},
            "manual_review",
            "unclassified_recovery_failure",
        ),
    ],
)
def test_recovery_settlement_records_failure(
    recovery_settlement_harness,
    error_code,
    expected_status,
    persisted_error,
):
    harness = recovery_settlement_harness

    original_attempt = snapshot_record(
        harness.attempt,
    )

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    decision = harness.repository.record_failure(
        claim=harness.claim,
        error_code=error_code,
        clock=harness.clock,
    )

    assert decision == expected_status

    assert snapshot_record(harness.attempt) == {
        **original_attempt,
        "status": expected_status,
        "finished_at": harness.clock.return_value,
        "error_code": persisted_error,
    }

    expected_execution = original_execution

    if expected_status != "retry":
        expected_execution = {
            **original_execution,
            "status": "indeterminate",
            "finished_at": harness.clock.return_value,
            "error_code": persisted_error,
        }

    assert (
        snapshot_record(
            harness.execution,
        )
        == expected_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.session.flush.assert_called_once_with()

    harness.session.add.assert_not_called()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()

    harness.session.delete.assert_not_called()

    harness.clock.assert_called_once_with()


def assert_recovery_settlement_rejected(
    harness,
    error_code,
):
    original_attempt = snapshot_record(
        harness.attempt,
    )

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match=error_code,
    ) as captured:
        harness.repository.record_failure(
            claim=harness.claim,
            error_code="recovery_health_check_failed",
            clock=harness.clock,
        )

    assert captured.value.code == error_code

    assert (
        snapshot_record(
            harness.attempt,
        )
        == original_attempt
    )

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert_no_recovery_reservation(harness)


@pytest.mark.parametrize(
    "claim_problem",
    [
        "attempt_number",
        "claim_token",
        "started_at",
        "lease_expires_at",
        "context",
    ],
)
def test_recovery_settlement_rejects_mismatched_claim(
    recovery_settlement_harness,
    claim_problem,
):
    harness = recovery_settlement_harness

    if claim_problem == "attempt_number":
        changes = {
            "attempt_number": 2,
        }

    elif claim_problem == "claim_token":
        changes = {
            "claim_token": uuid4(),
        }

    elif claim_problem == "started_at":
        changes = {
            "started_at": (harness.claim.started_at + timedelta(microseconds=1)),
        }

    elif claim_problem == "lease_expires_at":
        changes = {
            "lease_expires_at": (harness.claim.lease_expires_at + timedelta(seconds=1)),
        }

    else:
        changes = {
            "context": replace(
                harness.context,
                acknowledgement_received_at=(
                    harness.context.acknowledgement_received_at + timedelta(seconds=1)
                ),
            ),
        }

    harness.claim = replace(
        harness.claim,
        **changes,
    )

    assert_recovery_settlement_rejected(
        harness,
        "recovery_claim_mismatch",
    )


@pytest.mark.parametrize(
    "offset",
    [
        timedelta(0),
        timedelta(microseconds=1),
        timedelta(seconds=30),
    ],
)
def test_recovery_settlement_rejects_expired_lease(
    recovery_settlement_harness,
    offset,
):
    harness = recovery_settlement_harness

    harness.clock.return_value = harness.claim.lease_expires_at + offset

    assert_recovery_settlement_rejected(
        harness,
        "recovery_attempt_lease_expired",
    )


def test_recovery_settlement_accepts_active_lease_boundary(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.clock.return_value = harness.claim.lease_expires_at - timedelta(
        microseconds=1
    )

    decision = harness.repository.record_failure(
        claim=harness.claim,
        error_code="recovery_health_check_failed",
        clock=harness.clock,
    )

    assert decision == "retry"

    assert harness.attempt.status == "retry"

    assert harness.attempt.finished_at == (harness.clock.return_value)

    harness.session.flush.assert_called_once_with()


def test_recovery_settlement_rejects_completed_attempt(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.attempt.status = "retry"

    harness.attempt.finished_at = harness.attempt.started_at + timedelta(seconds=2)

    harness.attempt.error_code = "recovery_health_check_failed"

    assert_recovery_settlement_rejected(
        harness,
        "recovery_attempt_not_running",
    )


def test_recovery_settlement_rejects_stale_worker(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.attempt.status = "interrupted"

    harness.attempt.finished_at = harness.attempt.lease_expires_at

    harness.attempt.error_code = "recovery_attempt_interrupted"

    second_attempt = make_historical_recovery_attempt(
        harness,
        attempt_number=2,
        started_offset=165,
        finished_offset=None,
        status="running",
        error_code=None,
    )

    original_second = snapshot_record(
        second_attempt,
    )

    harness.session.scalars.return_value.all.return_value = [
        harness.attempt,
        second_attempt,
    ]

    harness.clock.return_value = second_attempt.started_at + timedelta(seconds=5)

    assert_recovery_settlement_rejected(
        harness,
        "recovery_claim_mismatch",
    )

    assert (
        snapshot_record(
            second_attempt,
        )
        == original_second
    )


@pytest.mark.parametrize(
    "invalid_timestamp",
    [
        None,
        NOW.replace(tzinfo=None),
        NOW - timedelta(seconds=1),
    ],
)
def test_recovery_settlement_rejects_invalid_clock(
    recovery_settlement_harness,
    invalid_timestamp,
):
    harness = recovery_settlement_harness

    harness.clock.return_value = invalid_timestamp

    assert_recovery_settlement_rejected(
        harness,
        "invalid_recovery_timestamp",
    )


def test_recovery_settlement_rejects_invalid_context(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.intent.fault_generation = 999

    assert_recovery_settlement_rejected(
        harness,
        "invalid_recovery_context",
    )

    harness.clock.assert_not_called()


def test_recovery_settlement_rejects_terminal_execution(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.execution.status = "succeeded"

    assert_recovery_settlement_rejected(
        harness,
        "execution_not_pending_recovery",
    )

    harness.clock.assert_not_called()


def test_recovery_settlement_rejects_missing_execution(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.session.get.side_effect = None

    harness.session.get.return_value = None

    with pytest.raises(
        LookupError,
        match="Execution not found",
    ):
        harness.repository.record_failure(
            claim=harness.claim,
            error_code="recovery_health_check_failed",
            clock=harness.clock,
        )

    harness.clock.assert_not_called()

    assert_no_recovery_reservation(harness)


def test_recovery_settlement_rejects_invalid_claim(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.claim = None

    assert_recovery_settlement_rejected(
        harness,
        "invalid_recovery_claim",
    )

    harness.session.get.assert_not_called()

    harness.clock.assert_not_called()


def test_recovery_settlement_reads_clock_after_lock(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    def read_clock():
        harness.session.get.assert_has_calls(
            [
                call(
                    RemediationExecution,
                    harness.execution.id,
                    with_for_update=True,
                    populate_existing=True,
                ),
                call(
                    RemediationResetIntent,
                    harness.execution.id,
                    populate_existing=True,
                ),
            ]
        )

        harness.session.scalars.assert_called_once()

        return harness.clock.return_value

    harness.clock.side_effect = read_clock

    decision = harness.repository.record_failure(
        claim=harness.claim,
        error_code="recovery_health_check_failed",
        clock=harness.clock,
    )

    assert decision == "retry"

    harness.clock.assert_called_once_with()


def test_recovery_settlement_propagates_flush_failure(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.session.flush.side_effect = SQLAlchemyError(
        "Synthetic settlement failure",
    )

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic settlement failure",
    ):
        harness.repository.record_failure(
            claim=harness.claim,
            error_code="recovery_fault_state_changed",
            clock=harness.clock,
        )

    harness.session.flush.assert_called_once_with()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()


@pytest.fixture
def successful_settlement_harness(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.attempt.started_at += timedelta(seconds=5)

    harness.attempt.lease_expires_at += timedelta(seconds=5)

    harness.claim = replace(
        harness.claim,
        started_at=harness.attempt.started_at,
        lease_expires_at=harness.attempt.lease_expires_at,
    )

    harness.clock.return_value = harness.claim.started_at + timedelta(seconds=5)

    harness.evidence = RecoveryEvidence(
        fault=harness.context.acknowledged_fault,
        evaluation_time=(harness.claim.started_at + timedelta(seconds=1)),
        scraped_at=harness.claim.started_at,
        target_instance=(harness.context.reset_evidence.target_instance),
        minimum_sample_count=12,
        health_endpoint_ok=True,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=0.0,
        p95_latency_seconds=0.12,
    )

    return harness


def test_recovery_success_settlement_persists_verified_result(
    successful_settlement_harness,
):
    harness = successful_settlement_harness

    original_execution = snapshot_record(
        harness.execution,
    )

    original_attempt = snapshot_record(
        harness.attempt,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    evidence = harness.evidence

    harness.repository.record_success(
        claim=harness.claim,
        evidence=evidence,
        clock=harness.clock,
    )

    assert snapshot_record(harness.attempt) == {
        **original_attempt,
        "status": "succeeded",
        "finished_at": harness.clock.return_value,
        "error_code": None,
    }

    assert snapshot_record(harness.execution) == {
        **original_execution,
        "status": "succeeded",
        "finished_at": harness.clock.return_value,
        "error_code": None,
        "verification_result": {
            "status": "verified",
            "evidence": {
                "fault": (
                    harness.context.acknowledged_fault.model_dump(
                        mode="json",
                    )
                ),
                "evaluation_time": (evidence.evaluation_time.isoformat()),
                "scraped_at": evidence.scraped_at.isoformat(),
                "target_instance": evidence.target_instance,
                "minimum_sample_count": 12,
                "health_endpoint_ok": True,
                "availability": 1.0,
                "request_rate": 5.0,
                "error_rate_percent": 0.0,
                "p95_latency_seconds": 0.12,
            },
        },
    }

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert harness.session.flush.call_count == 2

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()

    harness.session.add.assert_not_called()

    harness.session.delete.assert_not_called()

    harness.clock.assert_called_once_with()


def assert_recovery_success_rejected(
    harness,
    error_code,
):
    original_execution = snapshot_record(
        harness.execution,
    )

    original_attempt = snapshot_record(
        harness.attempt,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match=error_code,
    ) as captured:
        harness.repository.record_success(
            claim=harness.claim,
            evidence=harness.evidence,
            clock=harness.clock,
        )

    assert captured.value.code == error_code

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.attempt,
        )
        == original_attempt
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert_no_recovery_reservation(harness)


@pytest.mark.parametrize(
    ("evidence_problem", "error_code"),
    [
        (
            "invalid_type",
            "invalid_recovery_evidence",
        ),
        (
            "changed_fault",
            "recovery_fault_state_changed",
        ),
        (
            "wrong_target",
            "recovery_target_mismatch",
        ),
        (
            "expired_scrape",
            "recovery_evidence_expired",
        ),
        (
            "before_claim",
            "invalid_recovery_timestamp",
        ),
        (
            "future_evaluation",
            "invalid_recovery_timestamp",
        ),
        (
            "naive_evaluation",
            "invalid_recovery_timestamp",
        ),
    ],
)
def test_recovery_success_settlement_rejects_invalid_evidence(
    successful_settlement_harness,
    evidence_problem,
    error_code,
):
    harness = successful_settlement_harness

    if evidence_problem == "invalid_type":
        harness.evidence = None

    elif evidence_problem == "changed_fault":
        harness.evidence = replace(
            harness.evidence,
            fault=harness.context.reset_evidence.fault,
        )

    elif evidence_problem == "wrong_target":
        harness.evidence = replace(
            harness.evidence,
            target_instance="another-target:8000",
        )

    elif evidence_problem == "expired_scrape":
        harness.evidence = replace(
            harness.evidence,
            scraped_at=(harness.clock.return_value - timedelta(seconds=16)),
        )

    elif evidence_problem == "before_claim":
        earlier_time = harness.claim.started_at - timedelta(milliseconds=1)

        harness.evidence = replace(
            harness.evidence,
            evaluation_time=earlier_time,
            scraped_at=earlier_time,
        )

    elif evidence_problem == "future_evaluation":
        harness.evidence = replace(
            harness.evidence,
            evaluation_time=(harness.clock.return_value + timedelta(seconds=1)),
        )

    else:
        harness.evidence = replace(
            harness.evidence,
            evaluation_time=(
                harness.evidence.evaluation_time.replace(
                    tzinfo=None,
                )
            ),
        )

    assert_recovery_success_rejected(
        harness,
        error_code,
    )


@pytest.mark.parametrize(
    ("ownership_problem", "error_code"),
    [
        (
            "wrong_token",
            "recovery_claim_mismatch",
        ),
        (
            "expired_lease",
            "recovery_attempt_lease_expired",
        ),
        (
            "completed_attempt",
            "recovery_attempt_not_running",
        ),
        (
            "missing_history",
            "recovery_claim_mismatch",
        ),
    ],
)
def test_recovery_success_settlement_enforces_ownership(
    successful_settlement_harness,
    ownership_problem,
    error_code,
):
    harness = successful_settlement_harness

    if ownership_problem == "wrong_token":
        harness.claim = replace(
            harness.claim,
            claim_token=uuid4(),
        )

    elif ownership_problem == "expired_lease":
        harness.clock.return_value = harness.claim.lease_expires_at

    elif ownership_problem == "completed_attempt":
        harness.attempt.status = "retry"

        harness.attempt.finished_at = harness.attempt.started_at + timedelta(seconds=2)

        harness.attempt.error_code = "recovery_health_check_failed"

    else:
        harness.session.scalars.return_value.all.return_value = []

    assert_recovery_success_rejected(
        harness,
        error_code,
    )


def test_recovery_success_settlement_accepts_query_precision(
    successful_settlement_harness,
):
    harness = successful_settlement_harness

    harness.attempt.started_at += timedelta(
        microseconds=500,
    )

    harness.attempt.lease_expires_at += timedelta(
        microseconds=500,
    )

    harness.claim = replace(
        harness.claim,
        started_at=harness.attempt.started_at,
        lease_expires_at=harness.attempt.lease_expires_at,
    )

    query_time = harness.claim.started_at.replace(
        microsecond=(harness.claim.started_at.microsecond // 1000 * 1000),
    )

    harness.evidence = replace(
        harness.evidence,
        evaluation_time=query_time,
        scraped_at=query_time,
    )

    harness.repository.record_success(
        claim=harness.claim,
        evidence=harness.evidence,
        clock=harness.clock,
    )

    assert harness.execution.status == "succeeded"

    assert harness.attempt.status == "succeeded"


def test_recovery_success_settlement_propagates_flush_failure(
    successful_settlement_harness,
):
    harness = successful_settlement_harness

    harness.session.flush.side_effect = SQLAlchemyError(
        "Synthetic successful settlement failure",
    )

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic successful settlement failure",
    ):
        harness.repository.record_success(
            claim=harness.claim,
            evidence=harness.evidence,
            clock=harness.clock,
        )

    harness.session.flush.assert_called_once_with()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()


@pytest.mark.parametrize(
    "offset",
    [
        timedelta(0),
        timedelta(microseconds=1),
        timedelta(seconds=30),
    ],
)
def test_recovery_expiry_reconciliation_settles_interruption(
    recovery_settlement_harness,
    offset,
):
    harness = recovery_settlement_harness

    harness.clock.return_value = harness.claim.lease_expires_at + offset

    original_attempt = snapshot_record(
        harness.attempt,
    )

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    harness.repository.reconcile_expired_attempt(
        harness.execution.id,
        clock=harness.clock,
    )

    assert snapshot_record(harness.attempt) == {
        **original_attempt,
        "status": "interrupted",
        "finished_at": harness.clock.return_value,
        "error_code": "recovery_attempt_interrupted",
    }

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.session.flush.assert_called_once_with()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()

    harness.session.add.assert_not_called()

    harness.session.delete.assert_not_called()

    harness.clock.assert_called_once_with()


def assert_recovery_expiry_rejected(
    harness,
    error_code,
):
    original_attempt = snapshot_record(
        harness.attempt,
    )

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match=error_code,
    ) as captured:
        harness.repository.reconcile_expired_attempt(
            harness.execution.id,
            clock=harness.clock,
        )

    assert captured.value.code == error_code

    assert (
        snapshot_record(
            harness.attempt,
        )
        == original_attempt
    )

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert_no_recovery_reservation(harness)


@pytest.mark.parametrize(
    "remaining",
    [
        timedelta(microseconds=1),
        timedelta(seconds=5),
    ],
)
def test_recovery_expiry_reconciliation_preserves_active_worker(
    recovery_settlement_harness,
    remaining,
):
    harness = recovery_settlement_harness

    harness.clock.return_value = harness.claim.lease_expires_at - remaining

    assert_recovery_expiry_rejected(
        harness,
        "recovery_attempt_in_progress",
    )


@pytest.mark.parametrize(
    "history_problem",
    [
        "missing_history",
        "completed_attempt",
    ],
)
def test_recovery_expiry_reconciliation_requires_running_attempt(
    recovery_settlement_harness,
    history_problem,
):
    harness = recovery_settlement_harness

    harness.clock.return_value = harness.claim.lease_expires_at

    if history_problem == "missing_history":
        harness.session.scalars.return_value.all.return_value = []

    else:
        harness.attempt.status = "retry"

        harness.attempt.finished_at = harness.attempt.started_at + timedelta(seconds=5)

        harness.attempt.error_code = "recovery_health_check_failed"

    assert_recovery_expiry_rejected(
        harness,
        "recovery_attempt_not_running",
    )


def test_recovery_expiry_reconciliation_propagates_flush_failure(
    recovery_settlement_harness,
):
    harness = recovery_settlement_harness

    harness.clock.return_value = harness.claim.lease_expires_at

    harness.session.flush.side_effect = SQLAlchemyError(
        "Synthetic interruption settlement failure",
    )

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic interruption settlement failure",
    ):
        harness.repository.reconcile_expired_attempt(
            harness.execution.id,
            clock=harness.clock,
        )

    harness.session.flush.assert_called_once_with()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("deadline", "recovery_deadline_exceeded"),
        ("attempts", "recovery_attempts_exhausted"),
        (
            "interrupted_deadline",
            "recovery_deadline_exceeded",
        ),
    ],
)
def test_recovery_budget_finalizes_execution(
    recovery_reservation_harness,
    scenario,
    expected_error,
):
    harness = recovery_reservation_harness

    attempts = []

    elapsed = 300

    if scenario == "attempts":
        attempts = [
            make_historical_recovery_attempt(
                harness,
                attempt_number=number,
                started_offset=75 + (number - 1) * 35,
                finished_offset=80 + (number - 1) * 35,
            )
            for number in range(1, 6)
        ]

        elapsed = 250

    elif scenario == "interrupted_deadline":
        attempts = [
            make_historical_recovery_attempt(
                harness,
                status="interrupted",
                finished_offset=300,
                error_code="recovery_attempt_interrupted",
            ),
        ]

    harness.session.scalars.return_value.all.return_value = attempts

    harness.clock.return_value = harness.context.recovery_started_at + timedelta(
        seconds=elapsed
    )

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    original_attempts = [snapshot_record(attempt) for attempt in attempts]

    harness.repository.finalize_exhausted_recovery(
        harness.execution.id,
        clock=harness.clock,
    )

    assert snapshot_record(harness.execution) == {
        **original_execution,
        "status": "indeterminate",
        "finished_at": harness.clock.return_value,
        "error_code": expected_error,
    }

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    assert [snapshot_record(attempt) for attempt in attempts] == original_attempts

    harness.session.flush.assert_called_once_with()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_not_called()

    harness.session.add.assert_not_called()

    harness.session.delete.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "error_code"),
    [
        (
            "observation_window",
            "recovery_budget_not_exhausted",
        ),
        (
            "eligible",
            "recovery_budget_not_exhausted",
        ),
        (
            "cooldown",
            "recovery_budget_not_exhausted",
        ),
        (
            "active_claim",
            "recovery_attempt_in_progress",
        ),
        (
            "expired_claim",
            "recovery_attempt_lease_expired",
        ),
        (
            "terminal_history",
            "recovery_attempt_history_terminal",
        ),
    ],
)
def test_recovery_budget_rejects_premature_finalization(
    recovery_reservation_harness,
    scenario,
    error_code,
):
    harness = recovery_reservation_harness

    attempts = []

    elapsed = 75

    if scenario == "observation_window":
        elapsed = 74

    elif scenario == "cooldown":
        attempts = [
            make_historical_recovery_attempt(
                harness,
            ),
        ]

        elapsed = 90

    elif scenario in (
        "active_claim",
        "expired_claim",
    ):
        attempts = [
            make_historical_recovery_attempt(
                harness,
                status="running",
                finished_offset=None,
                error_code=None,
            ),
        ]

        elapsed = 90 if scenario == "active_claim" else 300

    elif scenario == "terminal_history":
        attempts = [
            make_historical_recovery_attempt(
                harness,
                status="succeeded",
                error_code=None,
            ),
        ]

        elapsed = 300

    harness.session.scalars.return_value.all.return_value = attempts

    harness.clock.return_value = harness.context.recovery_started_at + timedelta(
        seconds=elapsed
    )

    original_execution = snapshot_record(
        harness.execution,
    )

    original_attempts = [snapshot_record(attempt) for attempt in attempts]

    with pytest.raises(
        ExecutionSafetyError,
        match=error_code,
    ) as captured:
        harness.repository.finalize_exhausted_recovery(
            harness.execution.id,
            clock=harness.clock,
        )

    assert captured.value.code == error_code

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert [snapshot_record(attempt) for attempt in attempts] == original_attempts

    assert_no_recovery_reservation(harness)


@pytest.fixture
def reconciliation_service_harness(
    successful_settlement_harness,
    monkeypatch,
):
    source = successful_settlement_harness

    reservation_session = Mock(spec=Session)

    settlement_session = Mock(spec=Session)

    reservation_repository = Mock(
        spec=RecoveryAttemptRepository,
    )

    settlement_repository = Mock(
        spec=RecoveryAttemptRepository,
    )

    reservation_repository.reserve.return_value = source.claim

    session_factory = Mock(
        side_effect=[
            reservation_session,
            settlement_session,
        ],
    )

    def create_repository(session):
        if session is reservation_session:
            return reservation_repository

        assert session is settlement_session

        return settlement_repository

    repository_factory = Mock(
        side_effect=create_repository,
    )

    monkeypatch.setattr(
        reconciliation_service,
        "RecoveryAttemptRepository",
        repository_factory,
        raising=False,
    )

    dispatcher = Mock(
        spec=ActionDispatcher,
    )

    def verify_recovery(**kwargs):
        reservation_session.commit.assert_called_once_with()

        reservation_session.close.assert_called_once_with()

        settlement_session.commit.assert_not_called()

        assert session_factory.call_count == 1

        assert kwargs == {
            "reset_evidence": source.context.reset_evidence,
            "acknowledged_fault": (source.context.acknowledged_fault),
            "acknowledgement_received_at": (source.context.acknowledgement_received_at),
            "clock": source.clock,
        }

        return source.evidence

    dispatcher.verify_recovery.side_effect = verify_recovery

    service = RecoveryReconciliationService(
        session_factory=session_factory,
        dispatcher=dispatcher,
        clock=source.clock,
    )

    return SimpleNamespace(
        service=service,
        execution_id=source.execution.id,
        claim=source.claim,
        evidence=source.evidence,
        clock=source.clock,
        dispatcher=dispatcher,
        session_factory=session_factory,
        repository_factory=repository_factory,
        reservation_session=reservation_session,
        settlement_session=settlement_session,
        reservation_repository=reservation_repository,
        settlement_repository=settlement_repository,
    )


def assert_reconciliation_never_dispatches_reset(harness):
    harness.dispatcher.execute.assert_not_called()

    harness.dispatcher.get_fault_state.assert_not_called()

    harness.dispatcher.collect_reset_evidence.assert_not_called()


def test_recovery_orchestration_completes_verification(
    reconciliation_service_harness,
):
    harness = reconciliation_service_harness

    result = harness.service.reconcile(
        harness.execution_id,
    )

    assert result == "succeeded"

    harness.reservation_repository.reserve.assert_called_once_with(
        harness.execution_id,
        clock=harness.clock,
    )

    harness.dispatcher.verify_recovery.assert_called_once()

    settlement_clock = harness.settlement_repository.record_success.call_args.kwargs[
        "clock"
    ]

    assert callable(settlement_clock)

    assert settlement_clock is not harness.clock

    harness.settlement_repository.record_success.assert_called_once_with(
        claim=harness.claim,
        evidence=harness.evidence,
        clock=settlement_clock,
    )

    harness.settlement_repository.record_failure.assert_not_called()

    harness.reservation_session.commit.assert_called_once_with()

    harness.reservation_session.close.assert_called_once_with()

    harness.settlement_session.commit.assert_called_once_with()

    harness.settlement_session.close.assert_called_once_with()

    harness.reservation_session.rollback.assert_not_called()

    harness.settlement_session.rollback.assert_not_called()

    assert harness.session_factory.call_count == 2

    assert_reconciliation_never_dispatches_reset(
        harness,
    )


@pytest.mark.parametrize(
    ("error_code", "decision"),
    [
        (
            "recovery_health_check_failed",
            "retry",
        ),
        (
            "recovery_fault_state_changed",
            "indeterminate",
        ),
        (
            "invalid_recovery_metrics",
            "manual_review",
        ),
    ],
)
def test_recovery_orchestration_settles_verification_failure(
    reconciliation_service_harness,
    error_code,
    decision,
):
    harness = reconciliation_service_harness

    def fail_verification(**kwargs):
        harness.reservation_session.commit.assert_called_once_with()

        harness.reservation_session.close.assert_called_once_with()

        assert harness.session_factory.call_count == 1

        raise ExecutionSafetyError(
            error_code,
        )

    harness.dispatcher.verify_recovery.side_effect = fail_verification

    harness.settlement_repository.record_failure.return_value = decision

    result = harness.service.reconcile(
        harness.execution_id,
    )

    assert result == decision

    harness.dispatcher.verify_recovery.assert_called_once()

    harness.settlement_repository.record_failure.assert_called_once_with(
        claim=harness.claim,
        error_code=error_code,
        clock=harness.clock,
    )

    harness.settlement_repository.record_success.assert_not_called()

    harness.settlement_session.commit.assert_called_once_with()

    harness.settlement_session.close.assert_called_once_with()

    harness.reservation_session.rollback.assert_not_called()

    harness.settlement_session.rollback.assert_not_called()

    assert harness.session_factory.call_count == 2

    assert_reconciliation_never_dispatches_reset(
        harness,
    )


@pytest.mark.parametrize(
    ("error_code", "expected_result"),
    [
        (
            "recovery_window_incomplete",
            "waiting_for_window",
        ),
        (
            "recovery_retry_not_due",
            "waiting_for_retry",
        ),
        (
            "recovery_attempt_in_progress",
            "in_progress",
        ),
        (
            "recovery_attempt_lease_expired",
            "interrupted",
        ),
        (
            "recovery_deadline_exceeded",
            "indeterminate",
        ),
        (
            "recovery_attempts_exhausted",
            "indeterminate",
        ),
    ],
)
def test_recovery_orchestration_handles_scheduling_decisions(
    reconciliation_service_harness,
    error_code,
    expected_result,
):
    harness = reconciliation_service_harness

    harness.reservation_repository.reserve.side_effect = ExecutionSafetyError(
        error_code
    )

    result = harness.service.reconcile(
        harness.execution_id,
    )

    assert result == expected_result

    if expected_result == "interrupted":
        harness.reservation_repository.reconcile_expired_attempt.assert_called_once_with(
            harness.execution_id,
            clock=harness.clock,
        )

        harness.reservation_repository.finalize_exhausted_recovery.assert_not_called()

        harness.reservation_session.commit.assert_called_once_with()

    elif expected_result == "indeterminate":
        harness.reservation_repository.finalize_exhausted_recovery.assert_called_once_with(
            harness.execution_id,
            clock=harness.clock,
        )

        harness.reservation_repository.reconcile_expired_attempt.assert_not_called()

        harness.reservation_session.commit.assert_called_once_with()

    else:
        harness.reservation_repository.reconcile_expired_attempt.assert_not_called()

        harness.reservation_repository.finalize_exhausted_recovery.assert_not_called()

        harness.reservation_session.commit.assert_not_called()

    harness.reservation_session.close.assert_called_once_with()

    harness.reservation_session.rollback.assert_not_called()

    assert harness.session_factory.call_count == 1

    assert harness.dispatcher.mock_calls == []


def test_recovery_orchestration_propagates_integrity_failure(
    reconciliation_service_harness,
):
    harness = reconciliation_service_harness

    harness.reservation_repository.reserve.side_effect = ExecutionSafetyError(
        "invalid_recovery_attempt_history",
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_attempt_history",
    ):
        harness.service.reconcile(
            harness.execution_id,
        )

    harness.reservation_session.rollback.assert_called_once_with()

    harness.reservation_session.close.assert_called_once_with()

    harness.reservation_session.commit.assert_not_called()

    assert harness.session_factory.call_count == 1

    assert harness.dispatcher.mock_calls == []


def test_recovery_orchestration_blocks_uncommitted_reservation(
    reconciliation_service_harness,
):
    harness = reconciliation_service_harness

    harness.reservation_session.commit.side_effect = SQLAlchemyError(
        "Synthetic reservation commit failure",
    )

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic reservation commit failure",
    ):
        harness.service.reconcile(
            harness.execution_id,
        )

    harness.reservation_session.rollback.assert_called_once_with()

    harness.reservation_session.close.assert_called_once_with()

    assert harness.session_factory.call_count == 1

    assert harness.dispatcher.mock_calls == []


def test_recovery_orchestration_preserves_unknown_interruption(
    reconciliation_service_harness,
):
    harness = reconciliation_service_harness

    harness.dispatcher.verify_recovery.side_effect = RuntimeError(
        "Synthetic unexpected interruption",
    )

    with pytest.raises(
        RuntimeError,
        match="Synthetic unexpected interruption",
    ):
        harness.service.reconcile(
            harness.execution_id,
        )

    harness.reservation_session.commit.assert_called_once_with()

    harness.reservation_session.close.assert_called_once_with()

    assert harness.session_factory.call_count == 1

    assert harness.settlement_repository.mock_calls == []

    assert_reconciliation_never_dispatches_reset(
        harness,
    )


def test_recovery_orchestration_rolls_back_failed_settlement(
    reconciliation_service_harness,
):
    harness = reconciliation_service_harness

    harness.settlement_session.commit.side_effect = SQLAlchemyError(
        "Synthetic settlement commit failure",
    )

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic settlement commit failure",
    ):
        harness.service.reconcile(
            harness.execution_id,
        )

    harness.reservation_session.commit.assert_called_once_with()

    harness.reservation_session.close.assert_called_once_with()

    harness.settlement_repository.record_success.assert_called_once()

    harness.settlement_session.rollback.assert_called_once_with()

    harness.settlement_session.close.assert_called_once_with()

    harness.dispatcher.verify_recovery.assert_called_once()

    assert harness.session_factory.call_count == 2

    assert_reconciliation_never_dispatches_reset(
        harness,
    )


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
def test_execution_completion_delegates_to_reconciliation(
    monkeypatch,
    result,
):
    execution_id = uuid4()

    session_factory = Mock()

    dispatcher = Mock(spec=ActionDispatcher)

    clock = Mock()

    reconciliation = Mock(
        spec=RecoveryReconciliationService,
    )

    reconciliation.reconcile.return_value = result

    reconciliation_factory = Mock(
        return_value=reconciliation,
    )

    monkeypatch.setattr(
        execution_service_module,
        "RecoveryReconciliationService",
        reconciliation_factory,
        raising=False,
    )

    service = ExecutionService(
        session_factory=session_factory,
        dispatcher=dispatcher,
        clock=clock,
    )

    legacy_verifier = Mock(
        side_effect=AssertionError(
            "Legacy unclaimed recovery path invoked",
        ),
    )

    monkeypatch.setattr(
        service,
        "_verify_recovery",
        legacy_verifier,
    )

    assert (
        service.complete_recovery(
            execution_id=execution_id,
        )
        == result
    )

    reconciliation_factory.assert_called_once_with(
        session_factory=session_factory,
        dispatcher=dispatcher,
        clock=clock,
    )

    reconciliation.reconcile.assert_called_once_with(
        execution_id,
    )

    legacy_verifier.assert_not_called()

    session_factory.assert_not_called()

    assert dispatcher.mock_calls == []

    clock.assert_not_called()


def test_execution_completion_propagates_reconciliation_failure(
    monkeypatch,
):
    execution_id = uuid4()

    session_factory = Mock()

    dispatcher = Mock(spec=ActionDispatcher)

    clock = Mock()

    error = SQLAlchemyError(
        "Synthetic reconciliation failure",
    )

    reconciliation = Mock(
        spec=RecoveryReconciliationService,
    )

    reconciliation.reconcile.side_effect = error

    reconciliation_factory = Mock(
        return_value=reconciliation,
    )

    monkeypatch.setattr(
        execution_service_module,
        "RecoveryReconciliationService",
        reconciliation_factory,
        raising=False,
    )

    service = ExecutionService(
        session_factory=session_factory,
        dispatcher=dispatcher,
        clock=clock,
    )

    legacy_verifier = Mock(
        side_effect=AssertionError(
            "Legacy unclaimed recovery path invoked",
        ),
    )

    monkeypatch.setattr(
        service,
        "_verify_recovery",
        legacy_verifier,
    )

    with pytest.raises(
        SQLAlchemyError,
        match="Synthetic reconciliation failure",
    ) as captured:
        service.complete_recovery(
            execution_id=execution_id,
        )

    assert captured.value is error

    reconciliation.reconcile.assert_called_once_with(
        execution_id,
    )

    legacy_verifier.assert_not_called()

    session_factory.assert_not_called()

    assert dispatcher.mock_calls == []


@pytest.mark.parametrize(
    ("error_code", "decision"),
    [
        (
            "recovery_evidence_expired",
            "retry",
        ),
        (
            "recovery_error_rate_elevated",
            "retry",
        ),
        (
            "recovery_fault_state_changed",
            "indeterminate",
        ),
        (
            "invalid_recovery_evidence",
            "manual_review",
        ),
    ],
)
def test_recovery_orchestration_classifies_final_evidence_rejection(
    reconciliation_service_harness,
    error_code,
    decision,
):
    harness = reconciliation_service_harness

    failure_session = Mock(spec=Session)

    failure_repository = Mock(
        spec=RecoveryAttemptRepository,
    )

    failure_repository.record_failure.return_value = decision

    harness.session_factory.side_effect = [
        harness.reservation_session,
        harness.settlement_session,
        failure_session,
    ]

    harness.repository_factory.side_effect = [
        harness.reservation_repository,
        harness.settlement_repository,
        failure_repository,
    ]

    harness.settlement_repository.record_success.side_effect = ExecutionSafetyError(
        error_code
    )

    def settle_failure(**kwargs):
        harness.settlement_session.rollback.assert_called_once_with()

        harness.settlement_session.close.assert_called_once_with()

        settlement_clock = (
            harness.settlement_repository.record_success.call_args.kwargs["clock"]
        )

        assert callable(settlement_clock)

        assert settlement_clock is not harness.clock

        assert kwargs == {
            "claim": harness.claim,
            "error_code": error_code,
            "clock": settlement_clock,
        }

        return decision

    failure_repository.record_failure.side_effect = settle_failure

    result = harness.service.reconcile(
        harness.execution_id,
    )

    assert result == decision

    harness.reservation_session.commit.assert_called_once_with()

    harness.settlement_session.commit.assert_not_called()

    harness.settlement_session.rollback.assert_called_once_with()

    harness.settlement_session.close.assert_called_once_with()

    failure_repository.record_failure.assert_called_once()

    failure_repository.record_success.assert_not_called()

    failure_session.commit.assert_called_once_with()

    failure_session.close.assert_called_once_with()

    failure_session.rollback.assert_not_called()

    harness.dispatcher.verify_recovery.assert_called_once()

    assert harness.session_factory.call_count == 3

    assert_reconciliation_never_dispatches_reset(
        harness,
    )


@pytest.mark.parametrize(
    "error_code",
    [
        "recovery_claim_mismatch",
        "recovery_attempt_lease_expired",
        "recovery_attempt_not_running",
        "execution_not_pending_recovery",
        "invalid_recovery_attempt_history",
        "recovery_context_changed",
    ],
)
def test_recovery_orchestration_preserves_final_ownership_rejection(
    reconciliation_service_harness,
    error_code,
):
    harness = reconciliation_service_harness

    harness.settlement_repository.record_success.side_effect = ExecutionSafetyError(
        error_code
    )

    with pytest.raises(
        ExecutionSafetyError,
        match=error_code,
    ) as captured:
        harness.service.reconcile(
            harness.execution_id,
        )

    assert captured.value.code == error_code

    harness.reservation_session.commit.assert_called_once_with()

    harness.settlement_session.commit.assert_not_called()

    harness.settlement_session.rollback.assert_called_once_with()

    harness.settlement_session.close.assert_called_once_with()

    harness.settlement_repository.record_failure.assert_not_called()

    assert harness.session_factory.call_count == 2

    harness.dispatcher.verify_recovery.assert_called_once()

    assert_reconciliation_never_dispatches_reset(
        harness,
    )


@pytest.mark.parametrize(
    "clock_problem",
    [
        "missing",
        "naive",
        "regression",
        "before_evidence",
    ],
)
def test_complete_recovery_rejects_invalid_verification_completion_clock(
    recovery_completion_harness,
    clock_problem,
):
    harness = recovery_completion_harness

    if clock_problem == "missing":
        completed_at = None

    elif clock_problem == "naive":
        completed_at = harness.completed_at.replace(
            tzinfo=None,
        )

    elif clock_problem == "regression":
        completed_at = harness.started_at - timedelta(microseconds=1)

    else:
        completed_at = harness.evidence.evaluation_time - timedelta(microseconds=1)

    harness.clock.side_effect = [
        harness.started_at,
        completed_at,
    ]

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_timestamp",
    ):
        complete_recovery(harness)

    assert_completion_reservation_committed(
        harness,
    )

    harness.dispatcher.verify_recovery.assert_called_once()

    assert harness.factory.call_count == 1

    assert harness.clock.call_count == 2

    assert harness.sessions[1].mock_calls == []

    assert harness.sessions[2].mock_calls == []


def test_complete_recovery_rejects_failure_settlement_clock_regression(
    recovery_completion_harness,
):
    harness = recovery_completion_harness

    harness.evidence = replace(
        harness.evidence,
        error_rate_percent=10.0,
    )

    harness.clock.side_effect = [
        harness.started_at,
        harness.completed_at,
        harness.finished_at,
        harness.finished_at - timedelta(microseconds=1),
    ]

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_timestamp",
    ):
        complete_recovery(harness)

    assert_completion_reservation_committed(
        harness,
    )

    for index in (1, 2):
        session = harness.sessions[index]

        session.flush.assert_not_called()

        session.commit.assert_not_called()

        session.rollback.assert_called_once_with()

        session.close.assert_called_once_with()

        assert harness.executions[index].status == ("pending_recovery")

        assert harness.attempts[index].status == "running"

        assert harness.attempts[index].finished_at is None

    assert harness.factory.call_count == 3

    assert harness.clock.call_count == 4

    harness.dispatcher.verify_recovery.assert_called_once()


def test_recovery_safety_removes_unclaimed_finalizer():
    assert not hasattr(
        ExecutionRepository,
        "finalize_verified_recovery",
    )


@pytest.mark.parametrize(
    "verification_result",
    [
        None,
        {"status": "verified"},
    ],
)
def test_recovery_safety_blocks_generic_failure_finalization(
    recovery_finalization_harness,
    verification_result,
):
    harness = recovery_finalization_harness

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    with pytest.raises(
        ValueError,
        match="Pending recovery requires claim-based reconciliation",
    ):
        harness.repository.finish(
            harness.execution.id,
            status="indeterminate",
            finished_at=VERIFICATION_COMPLETED_AT,
            error_code="recovery_deadline_exceeded",
            verification_result=verification_result,
        )

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.session.flush.assert_not_called()

    assert_repository_transaction_ownership(
        harness,
    )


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
def test_recovery_safety_preserves_ineligible_execution(
    recovery_reservation_harness,
    status,
):
    harness = recovery_reservation_harness

    harness.execution.status = status

    if status in ("pending", "running"):
        harness.execution.acknowledgement_received_at = None

    original_execution = snapshot_record(
        harness.execution,
    )

    original_intent = snapshot_record(
        harness.intent,
    )

    dispatcher = Mock(spec=ActionDispatcher)

    factory = Mock(
        return_value=harness.session,
    )

    service = ExecutionService(
        session_factory=factory,
        dispatcher=dispatcher,
        clock=harness.clock,
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="execution_not_pending_recovery",
    ):
        service.complete_recovery(
            execution_id=harness.execution.id,
        )

    assert (
        snapshot_record(
            harness.execution,
        )
        == original_execution
    )

    assert (
        snapshot_record(
            harness.intent,
        )
        == original_intent
    )

    harness.session.get.assert_called_once_with(
        RemediationExecution,
        harness.execution.id,
        with_for_update=True,
        populate_existing=True,
    )

    harness.session.scalars.assert_not_called()

    harness.session.add.assert_not_called()

    harness.session.flush.assert_not_called()

    harness.session.commit.assert_not_called()

    harness.session.rollback.assert_called_once_with()

    harness.session.close.assert_called_once_with()

    harness.clock.assert_not_called()

    factory.assert_called_once_with()

    assert dispatcher.mock_calls == []
