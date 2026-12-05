from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import FaultState
from app.remediation.recovery_evidence import (
    RecoveryEvidence,
    validate_recovery_evidence,
)
from app.remediation.reset_evidence import ResetEvidence

RESET_AT = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)

NOW = RESET_AT + timedelta(seconds=75)


@pytest.fixture
def recovery_inputs():
    original_fault = FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="high_latency",
        changed_at=RESET_AT - timedelta(minutes=3),
    )

    reset_evidence = ResetEvidence(
        fault=original_fault,
        evaluation_time=RESET_AT - timedelta(seconds=1),
        scraped_at=RESET_AT - timedelta(seconds=6),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=0.0,
        p95_latency_seconds=0.9,
    )

    acknowledged_fault = original_fault.model_copy(
        update={
            "generation": 8,
            "mode": "normal",
            "changed_at": RESET_AT,
        },
    )

    evidence = RecoveryEvidence(
        fault=acknowledged_fault,
        evaluation_time=NOW,
        scraped_at=NOW - timedelta(seconds=5),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        health_endpoint_ok=True,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=0.0,
        p95_latency_seconds=0.12,
    )

    return reset_evidence, acknowledged_fault, evidence


def test_recovery_evidence_accepts_healthy_service(
    recovery_inputs,
):
    reset_evidence, acknowledged_fault, evidence = recovery_inputs

    assert (
        validate_recovery_evidence(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            evidence=evidence,
            evaluation_time=NOW,
        )
        is None
    )


def test_recovery_evidence_accepts_valid_boundaries(
    recovery_inputs,
):
    reset_evidence, acknowledged_fault, evidence = recovery_inputs

    evidence = replace(
        evidence,
        scraped_at=NOW - timedelta(seconds=15),
        minimum_sample_count=8,
        request_rate=0.2,
        error_rate_percent=9.99,
        p95_latency_seconds=0.499,
    )

    assert (
        validate_recovery_evidence(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            evidence=evidence,
            evaluation_time=NOW,
        )
        is None
    )


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        (
            {"target_instance": "different-target:8000"},
            "recovery_target_mismatch",
        ),
        (
            {"health_endpoint_ok": False},
            "recovery_health_check_failed",
        ),
        (
            {"health_endpoint_ok": 1},
            "recovery_health_check_failed",
        ),
        (
            {"minimum_sample_count": 7},
            "recovery_window_incomplete",
        ),
        (
            {"minimum_sample_count": 8.0},
            "recovery_window_incomplete",
        ),
        (
            {"availability": 0.0},
            "recovery_target_unavailable",
        ),
        (
            {"availability": True},
            "invalid_recovery_metrics",
        ),
        (
            {"request_rate": 0.199},
            "insufficient_recovery_traffic",
        ),
        (
            {"request_rate": -1.0},
            "invalid_recovery_metrics",
        ),
        (
            {"error_rate_percent": 10.0},
            "recovery_error_rate_elevated",
        ),
        (
            {"error_rate_percent": -1.0},
            "invalid_recovery_metrics",
        ),
        (
            {"error_rate_percent": 101.0},
            "invalid_recovery_metrics",
        ),
        (
            {"p95_latency_seconds": 0.5},
            "recovery_latency_elevated",
        ),
        (
            {"p95_latency_seconds": -0.1},
            "invalid_recovery_metrics",
        ),
        (
            {"error_rate_percent": float("nan")},
            "invalid_recovery_metrics",
        ),
        (
            {"p95_latency_seconds": float("inf")},
            "invalid_recovery_metrics",
        ),
        (
            {"request_rate": None},
            "invalid_recovery_metrics",
        ),
        (
            {"evaluation_time": NOW.replace(tzinfo=None)},
            "invalid_recovery_timestamp",
        ),
        (
            {"scraped_at": NOW.replace(tzinfo=None)},
            "invalid_recovery_timestamp",
        ),
        (
            {"scraped_at": NOW + timedelta(seconds=1)},
            "invalid_recovery_timestamp",
        ),
        (
            {"scraped_at": NOW - timedelta(seconds=16)},
            "recovery_evidence_expired",
        ),
        (
            {"evaluation_time": NOW - timedelta(seconds=1)},
            "recovery_window_incomplete",
        ),
    ],
)
def test_recovery_evidence_rejects_invalid_measurements(
    recovery_inputs,
    overrides,
    expected_error,
):
    reset_evidence, acknowledged_fault, evidence = recovery_inputs

    evidence = replace(evidence, **overrides)

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_recovery_evidence(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            evidence=evidence,
            evaluation_time=NOW,
        )

    assert captured.value.code == expected_error


@pytest.mark.parametrize(
    "overrides",
    [
        {"instance_id": uuid4()},
        {"generation": 9},
        {"mode": "high_latency"},
        {"changed_at": RESET_AT - timedelta(seconds=2)},
    ],
)
def test_recovery_evidence_rejects_invalid_acknowledgement(
    recovery_inputs,
    overrides,
):
    reset_evidence, acknowledged_fault, evidence = recovery_inputs

    acknowledged_fault = acknowledged_fault.model_copy(
        update=overrides,
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_recovery_evidence(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            evidence=evidence,
            evaluation_time=NOW,
        )

    assert captured.value.code == "invalid_recovery_acknowledgement"


@pytest.mark.parametrize(
    "overrides",
    [
        {"instance_id": uuid4()},
        {"generation": 9},
        {"mode": "error_rate"},
        {"changed_at": RESET_AT + timedelta(seconds=1)},
    ],
)
def test_recovery_evidence_rejects_changed_fault_state(
    recovery_inputs,
    overrides,
):
    reset_evidence, acknowledged_fault, evidence = recovery_inputs

    evidence = replace(
        evidence,
        fault=acknowledged_fault.model_copy(
            update=overrides,
        ),
    )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_recovery_evidence(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            evidence=evidence,
            evaluation_time=NOW,
        )

    assert captured.value.code == "recovery_fault_state_changed"


@pytest.mark.parametrize(
    ("evaluation_time", "expected_error"),
    [
        (
            NOW - timedelta(seconds=1),
            "invalid_recovery_timestamp",
        ),
        (
            NOW.replace(tzinfo=None),
            "invalid_recovery_timestamp",
        ),
        (
            NOW + timedelta(seconds=10, microseconds=1),
            "recovery_evidence_expired",
        ),
    ],
)
def test_recovery_evidence_rejects_invalid_verification_time(
    recovery_inputs,
    evaluation_time,
    expected_error,
):
    reset_evidence, acknowledged_fault, evidence = recovery_inputs

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_recovery_evidence(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            evidence=evidence,
            evaluation_time=evaluation_time,
        )

    assert captured.value.code == expected_error


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        ("missing_reset_evidence", "invalid_recovery_evidence"),
        ("missing_recovery_evidence", "invalid_recovery_evidence"),
        ("invalid_original_fault", "invalid_recovery_acknowledgement"),
        ("invalid_acknowledged_fault", "invalid_recovery_acknowledgement"),
        ("invalid_current_fault", "recovery_fault_state_changed"),
        ("original_fault_normal", "invalid_recovery_acknowledgement"),
        ("naive_reset_timestamp", "invalid_recovery_timestamp"),
        ("empty_target", "recovery_target_mismatch"),
    ],
)
def test_recovery_evidence_rejects_malformed_inputs(
    recovery_inputs,
    scenario,
    expected_error,
):
    reset_evidence, acknowledged_fault, evidence = recovery_inputs

    if scenario == "missing_reset_evidence":
        reset_evidence = None

    elif scenario == "missing_recovery_evidence":
        evidence = None

    elif scenario == "invalid_original_fault":
        reset_evidence = replace(
            reset_evidence,
            fault=reset_evidence.fault.model_copy(
                update={"generation": -1},
            ),
        )

    elif scenario == "invalid_acknowledged_fault":
        acknowledged_fault = acknowledged_fault.model_copy(
            update={"generation": -1},
        )

    elif scenario == "invalid_current_fault":
        evidence = replace(
            evidence,
            fault=evidence.fault.model_copy(
                update={"generation": -1},
            ),
        )

    elif scenario == "original_fault_normal":
        reset_evidence = replace(
            reset_evidence,
            fault=reset_evidence.fault.model_copy(
                update={"mode": "normal"},
            ),
        )

    elif scenario == "naive_reset_timestamp":
        reset_evidence = replace(
            reset_evidence,
            evaluation_time=(reset_evidence.evaluation_time.replace(tzinfo=None)),
        )

    elif scenario == "empty_target":
        evidence = replace(
            evidence,
            target_instance="",
        )

    with pytest.raises(ExecutionSafetyError) as captured:
        validate_recovery_evidence(
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            evidence=evidence,
            evaluation_time=NOW,
        )

    assert captured.value.code == expected_error
