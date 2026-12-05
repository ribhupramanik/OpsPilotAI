from collections.abc import Callable
from datetime import UTC, datetime

import httpx

from app.observability.prometheus import PrometheusClient
from app.remediation.action_handlers import check_service_health
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
    FaultStateError,
)
from app.remediation.recovery_evidence import (
    MIN_RECOVERY_AGE,
    RecoveryEvidence,
    validate_recovery_evidence,
)
from app.remediation.recovery_metrics import (
    RecoveryMetricsEvidence,
    collect_recovery_metrics,
)
from app.remediation.reset_evidence import (
    ResetEvidence,
    _is_aware_datetime,
)


def _confirm_fault_state(
    *,
    fault_client: FaultControlClient,
    acknowledged_fault: FaultState,
) -> FaultState:
    try:
        current_fault = fault_client.get_state()

    except FaultStateError:
        raise ExecutionSafetyError(
            "recovery_fault_state_unavailable",
        ) from None

    try:
        current_fault = FaultState.model_validate(
            current_fault,
        )

    except ValueError:
        raise ExecutionSafetyError(
            "recovery_fault_state_changed",
        ) from None

    if current_fault != acknowledged_fault:
        raise ExecutionSafetyError(
            "recovery_fault_state_changed",
        )

    return current_fault


def verify_recovery(
    *,
    reset_evidence: ResetEvidence,
    acknowledged_fault: FaultState,
    acknowledgement_received_at: datetime,
    fault_client: FaultControlClient,
    demo_http: httpx.Client,
    prometheus_client: PrometheusClient,
    clock: Callable[[], datetime],
) -> RecoveryEvidence:
    evaluation_time = clock()

    if not isinstance(reset_evidence, ResetEvidence):
        raise ExecutionSafetyError(
            "invalid_recovery_evidence",
        )

    if not all(
        _is_aware_datetime(value)
        for value in (
            reset_evidence.evaluation_time,
            acknowledgement_received_at,
            evaluation_time,
        )
    ):
        raise ExecutionSafetyError(
            "invalid_recovery_timestamp",
        )

    if (
        acknowledgement_received_at < reset_evidence.evaluation_time
        or acknowledgement_received_at > evaluation_time
    ):
        raise ExecutionSafetyError(
            "invalid_recovery_timestamp",
        )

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

    recovery_started_at = max(
        acknowledged_fault.changed_at,
        acknowledgement_received_at,
    )

    if recovery_started_at > evaluation_time:
        raise ExecutionSafetyError(
            "invalid_recovery_timestamp",
        )

    query_time = evaluation_time.astimezone(UTC)

    query_time = query_time.replace(
        microsecond=(query_time.microsecond // 1000 * 1000),
    )

    if query_time - recovery_started_at < MIN_RECOVERY_AGE:
        raise ExecutionSafetyError(
            "recovery_window_incomplete",
        )

    _confirm_fault_state(
        fault_client=fault_client,
        acknowledged_fault=acknowledged_fault,
    )

    health = check_service_health(
        demo_http=demo_http,
        target_service="demo-api",
    )

    if (
        health["status"] != "succeeded"
        or health["details"]["health_endpoint_ok"] is not True
    ):
        raise ExecutionSafetyError(
            "recovery_health_check_failed",
        )

    metrics = collect_recovery_metrics(
        target_instance=reset_evidence.target_instance,
        recovery_started_at=recovery_started_at,
        evaluation_time=query_time,
        prometheus_client=prometheus_client,
    )

    if not isinstance(metrics, RecoveryMetricsEvidence):
        raise ExecutionSafetyError(
            "invalid_recovery_evidence",
        )

    if metrics.evaluation_time != query_time:
        raise ExecutionSafetyError(
            "invalid_recovery_timestamp",
        )

    current_fault = _confirm_fault_state(
        fault_client=fault_client,
        acknowledged_fault=acknowledged_fault,
    )

    completed_at = clock()

    if not _is_aware_datetime(completed_at) or completed_at < evaluation_time:
        raise ExecutionSafetyError(
            "invalid_recovery_timestamp",
        )

    evidence = RecoveryEvidence(
        fault=current_fault,
        evaluation_time=metrics.evaluation_time,
        scraped_at=metrics.scraped_at,
        target_instance=metrics.target_instance,
        minimum_sample_count=metrics.minimum_sample_count,
        health_endpoint_ok=True,
        availability=metrics.availability,
        request_rate=metrics.request_rate,
        error_rate_percent=metrics.error_rate_percent,
        p95_latency_seconds=metrics.p95_latency_seconds,
    )

    validate_recovery_evidence(
        reset_evidence=reset_evidence,
        acknowledged_fault=acknowledged_fault,
        evidence=evidence,
        evaluation_time=completed_at,
    )

    return evidence
