from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.reconciliation_policy import (
    classify_recovery_failure,
    evaluate_recovery_schedule,
)

RECOVERY_STARTED_AT = datetime(
    2026,
    12,
    5,
    7,
    30,
    tzinfo=UTC,
)


@pytest.mark.parametrize(
    ("elapsed", "expected_decision"),
    [
        (
            timedelta(seconds=0),
            "wait_for_window",
        ),
        (
            timedelta(seconds=74),
            "wait_for_window",
        ),
        (
            timedelta(
                seconds=74,
                microseconds=999999,
            ),
            "wait_for_window",
        ),
        (
            timedelta(seconds=75),
            "verify",
        ),
        (
            timedelta(seconds=76),
            "verify",
        ),
        (
            timedelta(
                seconds=299,
                microseconds=999999,
            ),
            "verify",
        ),
        (
            timedelta(seconds=300),
            "deadline_exceeded",
        ),
        (
            timedelta(seconds=301),
            "deadline_exceeded",
        ),
    ],
)
def test_initial_recovery_schedule(
    elapsed,
    expected_decision,
):
    decision = evaluate_recovery_schedule(
        recovery_started_at=RECOVERY_STARTED_AT,
        evaluation_time=(RECOVERY_STARTED_AT + elapsed),
        attempts_used=0,
        last_attempt_finished_at=None,
    )

    assert decision == expected_decision


@pytest.mark.parametrize(
    (
        "attempts_used",
        "last_attempt_offset",
        "evaluation_offset",
        "expected_decision",
    ),
    [
        (
            1,
            timedelta(seconds=80),
            timedelta(seconds=80),
            "wait_for_retry",
        ),
        (
            1,
            timedelta(seconds=80),
            timedelta(
                seconds=109,
                microseconds=999999,
            ),
            "wait_for_retry",
        ),
        (
            1,
            timedelta(seconds=80),
            timedelta(seconds=110),
            "verify",
        ),
        (
            1,
            timedelta(seconds=80),
            timedelta(seconds=111),
            "verify",
        ),
        (
            4,
            timedelta(seconds=200),
            timedelta(seconds=230),
            "verify",
        ),
        (
            5,
            timedelta(seconds=200),
            timedelta(seconds=200),
            "attempts_exhausted",
        ),
        (
            5,
            timedelta(seconds=200),
            timedelta(seconds=300),
            "deadline_exceeded",
        ),
    ],
)
def test_recovery_retry_schedule(
    attempts_used,
    last_attempt_offset,
    evaluation_offset,
    expected_decision,
):
    decision = evaluate_recovery_schedule(
        recovery_started_at=RECOVERY_STARTED_AT,
        evaluation_time=(RECOVERY_STARTED_AT + evaluation_offset),
        attempts_used=attempts_used,
        last_attempt_finished_at=(RECOVERY_STARTED_AT + last_attempt_offset),
    )

    assert decision == expected_decision


@pytest.mark.parametrize(
    ("microseconds", "expected_decision"),
    [
        (500, "wait_for_window"),
        (1000, "verify"),
    ],
)
def test_recovery_schedule_respects_query_precision(
    microseconds,
    expected_decision,
):
    recovery_started_at = RECOVERY_STARTED_AT + timedelta(microseconds=500)

    evaluation_time = RECOVERY_STARTED_AT + timedelta(
        seconds=75,
        microseconds=microseconds,
    )

    decision = evaluate_recovery_schedule(
        recovery_started_at=recovery_started_at,
        evaluation_time=evaluation_time,
        attempts_used=0,
        last_attempt_finished_at=None,
    )

    assert decision == expected_decision


@pytest.mark.parametrize(
    "attempts_used",
    [
        -1,
        True,
        1.0,
        "1",
        None,
        6,
    ],
)
def test_recovery_schedule_rejects_invalid_attempt_count(
    attempts_used,
):
    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_attempt_history",
    ) as captured:
        evaluate_recovery_schedule(
            recovery_started_at=RECOVERY_STARTED_AT,
            evaluation_time=(RECOVERY_STARTED_AT + timedelta(seconds=100)),
            attempts_used=attempts_used,
            last_attempt_finished_at=None,
        )

    assert captured.value.code == ("invalid_recovery_attempt_history")


@pytest.mark.parametrize(
    ("attempts_used", "last_attempt_offset"),
    [
        (
            0,
            timedelta(seconds=80),
        ),
        (
            1,
            None,
        ),
        (
            1,
            timedelta(seconds=74),
        ),
        (
            1,
            timedelta(seconds=101),
        ),
    ],
)
def test_recovery_schedule_rejects_inconsistent_attempt_history(
    attempts_used,
    last_attempt_offset,
):
    last_attempt_finished_at = (
        None
        if last_attempt_offset is None
        else RECOVERY_STARTED_AT + last_attempt_offset
    )

    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_attempt_history",
    ):
        evaluate_recovery_schedule(
            recovery_started_at=RECOVERY_STARTED_AT,
            evaluation_time=(RECOVERY_STARTED_AT + timedelta(seconds=100)),
            attempts_used=attempts_used,
            last_attempt_finished_at=(last_attempt_finished_at),
        )


@pytest.mark.parametrize(
    ("recovery_started_at", "evaluation_time"),
    [
        (
            None,
            RECOVERY_STARTED_AT,
        ),
        (
            RECOVERY_STARTED_AT.replace(tzinfo=None),
            RECOVERY_STARTED_AT,
        ),
        (
            RECOVERY_STARTED_AT,
            "2026-12-05T07:31:15Z",
        ),
        (
            RECOVERY_STARTED_AT,
            RECOVERY_STARTED_AT.replace(tzinfo=None),
        ),
        (
            RECOVERY_STARTED_AT,
            RECOVERY_STARTED_AT - timedelta(microseconds=1),
        ),
    ],
)
def test_recovery_schedule_rejects_invalid_timestamps(
    recovery_started_at,
    evaluation_time,
):
    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_timestamp",
    ) as captured:
        evaluate_recovery_schedule(
            recovery_started_at=recovery_started_at,
            evaluation_time=evaluation_time,
            attempts_used=0,
            last_attempt_finished_at=None,
        )

    assert captured.value.code == ("invalid_recovery_timestamp")


@pytest.mark.parametrize(
    "last_attempt_finished_at",
    [
        (RECOVERY_STARTED_AT + timedelta(seconds=80)).replace(tzinfo=None),
        "2026-12-05T07:31:20Z",
    ],
)
def test_recovery_schedule_rejects_invalid_attempt_timestamp(
    last_attempt_finished_at,
):
    with pytest.raises(
        ExecutionSafetyError,
        match="invalid_recovery_timestamp",
    ):
        evaluate_recovery_schedule(
            recovery_started_at=RECOVERY_STARTED_AT,
            evaluation_time=(RECOVERY_STARTED_AT + timedelta(seconds=120)),
            attempts_used=1,
            last_attempt_finished_at=(last_attempt_finished_at),
        )


def test_recovery_schedule_accepts_timezone_offsets():
    offset_timezone = timezone(
        timedelta(hours=5, minutes=30),
    )

    decision = evaluate_recovery_schedule(
        recovery_started_at=(
            RECOVERY_STARTED_AT.astimezone(
                offset_timezone,
            )
        ),
        evaluation_time=(RECOVERY_STARTED_AT + timedelta(seconds=75)),
        attempts_used=0,
        last_attempt_finished_at=None,
    )

    assert decision == "verify"


@pytest.mark.parametrize(
    "error_code",
    [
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
    ],
)
def test_classifies_retryable_recovery_failure(
    error_code,
):
    decision = classify_recovery_failure(
        error_code=error_code,
    )

    assert decision == "retry"


@pytest.mark.parametrize(
    "error_code",
    [
        "recovery_fault_state_changed",
        "recovery_target_mismatch",
        "scrape_target_mismatch",
    ],
)
def test_classifies_definitive_recovery_failure(
    error_code,
):
    decision = classify_recovery_failure(
        error_code=error_code,
    )

    assert decision == "indeterminate"


@pytest.mark.parametrize(
    "error_code",
    [
        "invalid_recovery_acknowledgement",
        "invalid_recovery_evidence",
        "invalid_recovery_timestamp",
        "invalid_recovery_metrics",
        "invalid_scrape_evidence",
        "invalid_recovery_context",
        "recovery_context_changed",
        "invalid_recovery_attempt_history",
        "execution_not_pending_recovery",
    ],
)
def test_classifies_recovery_integrity_failure(
    error_code,
):
    decision = classify_recovery_failure(
        error_code=error_code,
    )

    assert decision == "manual_review"


@pytest.mark.parametrize(
    "error_code",
    [
        "unknown_recovery_failure",
        "SCRAPE_QUERY_FAILED",
        " scrape_query_failed",
        "scrape_query_failed ",
        "",
        None,
        True,
        ["scrape_query_failed"],
        {"code": "scrape_query_failed"},
    ],
)
def test_unknown_recovery_failure_requires_manual_review(
    error_code,
):
    decision = classify_recovery_failure(
        error_code=error_code,
    )

    assert decision == "manual_review"
