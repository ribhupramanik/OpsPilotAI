from datetime import UTC, datetime, timedelta
from typing import Literal

from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.recovery_evidence import MIN_RECOVERY_AGE
from app.remediation.reset_evidence import _is_aware_datetime

MAX_RECOVERY_DURATION = timedelta(minutes=5)
MAX_RECOVERY_ATTEMPTS = 5
RECOVERY_RETRY_DELAY = timedelta(seconds=30)

RETRYABLE_RECOVERY_ERRORS = frozenset(
    {
        "recovery_fault_state_unavailable",
        "recovery_health_check_failed",
        "recovery_window_incomplete",
        "recovery_evidence_expired",
        "recovery_target_unavailable",
        "insufficient_recovery_traffic",
        "recovery_error_rate_elevated",
        "recovery_latency_elevated",
        "scrape_query_failed",
        "scrape_evidence_missing",
        "scrape_not_fresh",
        "scrape_timestamp_mismatch",
        "metric_window_incomplete",
    }
)

DEFINITIVE_RECOVERY_ERRORS = frozenset(
    {
        "recovery_fault_state_changed",
        "recovery_target_mismatch",
        "scrape_target_mismatch",
    }
)

RecoveryScheduleDecision = Literal[
    "wait_for_window",
    "wait_for_retry",
    "verify",
    "deadline_exceeded",
    "attempts_exhausted",
]

RecoveryFailureDecision = Literal[
    "retry",
    "indeterminate",
    "manual_review",
]


def classify_recovery_failure(
    *,
    error_code: str,
) -> RecoveryFailureDecision:
    if type(error_code) is not str:
        return "manual_review"

    if error_code in RETRYABLE_RECOVERY_ERRORS:
        return "retry"

    if error_code in DEFINITIVE_RECOVERY_ERRORS:
        return "indeterminate"

    return "manual_review"


def evaluate_recovery_schedule(
    *,
    recovery_started_at: datetime,
    evaluation_time: datetime,
    attempts_used: int,
    last_attempt_finished_at: datetime | None,
) -> RecoveryScheduleDecision:
    if not _is_aware_datetime(recovery_started_at) or not _is_aware_datetime(
        evaluation_time
    ):
        raise ExecutionSafetyError(
            "invalid_recovery_timestamp",
        )

    recovery_started_at = recovery_started_at.astimezone(UTC)
    evaluation_time = evaluation_time.astimezone(UTC)

    if evaluation_time < recovery_started_at:
        raise ExecutionSafetyError(
            "invalid_recovery_timestamp",
        )

    if (
        type(attempts_used) is not int
        or not 0 <= attempts_used <= MAX_RECOVERY_ATTEMPTS
    ):
        raise ExecutionSafetyError(
            "invalid_recovery_attempt_history",
        )

    if (attempts_used == 0) != (last_attempt_finished_at is None):
        raise ExecutionSafetyError(
            "invalid_recovery_attempt_history",
        )

    if last_attempt_finished_at is not None:
        if not _is_aware_datetime(last_attempt_finished_at):
            raise ExecutionSafetyError(
                "invalid_recovery_timestamp",
            )

        last_attempt_finished_at = last_attempt_finished_at.astimezone(UTC)

        if (
            last_attempt_finished_at - recovery_started_at < MIN_RECOVERY_AGE
            or last_attempt_finished_at > evaluation_time
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_attempt_history",
            )

    if evaluation_time - recovery_started_at >= MAX_RECOVERY_DURATION:
        return "deadline_exceeded"

    if attempts_used >= MAX_RECOVERY_ATTEMPTS:
        return "attempts_exhausted"

    query_time = evaluation_time.replace(
        microsecond=(evaluation_time.microsecond // 1000 * 1000),
    )

    if query_time - recovery_started_at < MIN_RECOVERY_AGE:
        return "wait_for_window"

    if (
        last_attempt_finished_at is not None
        and evaluation_time - last_attempt_finished_at < RECOVERY_RETRY_DELAY
    ):
        return "wait_for_retry"

    return "verify"
