from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite

from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import FaultState
from app.remediation.reset_evidence import (
    MAX_SCRAPE_AGE,
    MIN_ERROR_RATE_PERCENT,
    MIN_P95_LATENCY_SECONDS,
    MIN_REQUEST_RATE,
    MIN_SERIES_SAMPLES,
    ResetEvidence,
)

MIN_RECOVERY_AGE = timedelta(minutes=1) + MAX_SCRAPE_AGE


@dataclass(frozen=True, slots=True)
class RecoveryEvidence:
    fault: FaultState
    evaluation_time: datetime
    scraped_at: datetime
    target_instance: str
    minimum_sample_count: int
    health_endpoint_ok: bool
    availability: float
    request_rate: float
    error_rate_percent: float
    p95_latency_seconds: float


def _is_aware_datetime(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _is_finite_number(value: object) -> bool:
    return type(value) is int or (type(value) is float and isfinite(value))


def validate_recovery_evidence(
    *,
    reset_evidence: ResetEvidence,
    acknowledged_fault: FaultState,
    evidence: RecoveryEvidence,
    evaluation_time: datetime,
) -> None:
    if not isinstance(reset_evidence, ResetEvidence) or not isinstance(
        evidence, RecoveryEvidence
    ):
        raise ExecutionSafetyError("invalid_recovery_evidence")

    timestamps = (
        reset_evidence.evaluation_time,
        evidence.evaluation_time,
        evidence.scraped_at,
        evaluation_time,
    )

    if not all(_is_aware_datetime(value) for value in timestamps):
        raise ExecutionSafetyError("invalid_recovery_timestamp")

    try:
        original_fault = FaultState.model_validate(
            reset_evidence.fault,
        )

        acknowledged_fault = FaultState.model_validate(
            acknowledged_fault,
        )

    except ValueError:
        raise ExecutionSafetyError(
            "invalid_recovery_acknowledgement",
        ) from None

    if (
        original_fault.mode == "normal"
        or acknowledged_fault.instance_id != original_fault.instance_id
        or acknowledged_fault.generation != original_fault.generation + 1
        or acknowledged_fault.mode != "normal"
        or acknowledged_fault.changed_at < original_fault.changed_at
        or acknowledged_fault.changed_at < reset_evidence.evaluation_time
    ):
        raise ExecutionSafetyError(
            "invalid_recovery_acknowledgement",
        )

    try:
        current_fault = FaultState.model_validate(evidence.fault)

    except ValueError:
        raise ExecutionSafetyError(
            "recovery_fault_state_changed",
        ) from None

    if current_fault != acknowledged_fault:
        raise ExecutionSafetyError("recovery_fault_state_changed")

    if (
        evidence.evaluation_time > evaluation_time
        or evidence.scraped_at > evidence.evaluation_time
    ):
        raise ExecutionSafetyError("invalid_recovery_timestamp")

    if evidence.evaluation_time - acknowledged_fault.changed_at < MIN_RECOVERY_AGE:
        raise ExecutionSafetyError("recovery_window_incomplete")

    if evaluation_time - evidence.scraped_at > MAX_SCRAPE_AGE:
        raise ExecutionSafetyError("recovery_evidence_expired")

    if (
        not evidence.target_instance
        or evidence.target_instance != reset_evidence.target_instance
    ):
        raise ExecutionSafetyError("recovery_target_mismatch")

    if (
        type(evidence.minimum_sample_count) is not int
        or evidence.minimum_sample_count < MIN_SERIES_SAMPLES
    ):
        raise ExecutionSafetyError("recovery_window_incomplete")

    if evidence.health_endpoint_ok is not True:
        raise ExecutionSafetyError("recovery_health_check_failed")

    measurements = (
        evidence.availability,
        evidence.request_rate,
        evidence.error_rate_percent,
        evidence.p95_latency_seconds,
    )

    if (
        not all(_is_finite_number(value) for value in measurements)
        or evidence.availability not in (0.0, 1.0)
        or evidence.request_rate < 0
        or not 0 <= evidence.error_rate_percent <= 100
        or evidence.p95_latency_seconds < 0
    ):
        raise ExecutionSafetyError("invalid_recovery_metrics")

    if evidence.availability != 1.0:
        raise ExecutionSafetyError("recovery_target_unavailable")

    if evidence.request_rate < MIN_REQUEST_RATE:
        raise ExecutionSafetyError("insufficient_recovery_traffic")

    if evidence.error_rate_percent >= MIN_ERROR_RATE_PERCENT:
        raise ExecutionSafetyError("recovery_error_rate_elevated")

    if evidence.p95_latency_seconds >= MIN_P95_LATENCY_SECONDS:
        raise ExecutionSafetyError("recovery_latency_elevated")
