import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationRecoveryAttempt,
    RemediationResetIntent,
)
from app.remediation.execution_repository import ExecutionRepository
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.reconciliation_policy import (
    DEFINITIVE_RECOVERY_ERRORS,
    MAX_RECOVERY_ATTEMPTS,
    MAX_RECOVERY_DURATION,
    RETRYABLE_RECOVERY_ERRORS,
    RecoveryFailureDecision,
    classify_recovery_failure,
    evaluate_recovery_schedule,
)
from app.remediation.recovery_context import (
    RecoveryContext,
    reconstruct_recovery_context,
)
from app.remediation.recovery_evidence import RecoveryEvidence
from app.remediation.reset_evidence import _is_aware_datetime

RECOVERY_ATTEMPT_LEASE = timedelta(seconds=60)

RECOVERY_SCHEDULE_ERRORS = {
    "wait_for_window": "recovery_window_incomplete",
    "wait_for_retry": "recovery_retry_not_due",
    "deadline_exceeded": "recovery_deadline_exceeded",
    "attempts_exhausted": "recovery_attempts_exhausted",
}

RETRYABLE_ATTEMPT_STATUSES = (
    "retry",
    "interrupted",
)

PERSISTABLE_RECOVERY_ERRORS = (
    RETRYABLE_RECOVERY_ERRORS
    | DEFINITIVE_RECOVERY_ERRORS
    | frozenset(
        {
            "invalid_recovery_acknowledgement",
            "invalid_recovery_evidence",
            "invalid_recovery_timestamp",
            "invalid_recovery_metrics",
            "invalid_scrape_evidence",
            "invalid_recovery_context",
            "recovery_context_changed",
            "invalid_recovery_attempt_history",
            "execution_not_pending_recovery",
        }
    )
)


@dataclass(frozen=True, slots=True)
class RecoveryClaim:
    context: RecoveryContext
    attempt_number: int
    claim_token: UUID
    started_at: datetime
    lease_expires_at: datetime


def _valid_settlement(
    attempt: RemediationRecoveryAttempt,
    *,
    finished_at: datetime,
    lease_expires_at: datetime,
) -> bool:
    if attempt.status == "succeeded":
        return attempt.error_code is None and finished_at < lease_expires_at

    if attempt.status == "interrupted":
        return (
            attempt.error_code == "recovery_attempt_interrupted"
            and finished_at >= lease_expires_at
        )

    return (
        attempt.status
        in (
            "retry",
            "indeterminate",
            "manual_review",
        )
        and type(attempt.error_code) is str
        and re.fullmatch(
            r"[a-z][a-z0-9_]{0,49}",
            attempt.error_code,
        )
        is not None
        and classify_recovery_failure(
            error_code=attempt.error_code,
        )
        == attempt.status
        and finished_at < lease_expires_at
    )


def _validate_attempt_history(
    *,
    context: RecoveryContext,
    attempts: Sequence[RemediationRecoveryAttempt],
    evaluation_time: datetime,
) -> None:
    recovery_started_at = context.recovery_started_at.astimezone(
        UTC,
    )

    deadline = recovery_started_at + MAX_RECOVERY_DURATION

    claim_tokens = set()

    previous_finished_at = None

    for number, attempt in enumerate(
        attempts,
        start=1,
    ):
        if (
            not isinstance(
                attempt,
                RemediationRecoveryAttempt,
            )
            or attempt.execution_id != context.execution_id
            or type(attempt.attempt_number) is not int
            or attempt.attempt_number != number
            or number > MAX_RECOVERY_ATTEMPTS
            or not isinstance(attempt.claim_token, UUID)
            or attempt.claim_token in claim_tokens
            or not _is_aware_datetime(attempt.started_at)
            or not _is_aware_datetime(attempt.lease_expires_at)
            or (
                attempt.finished_at is not None
                and not _is_aware_datetime(
                    attempt.finished_at,
                )
            )
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_attempt_history",
            )

        started_at = attempt.started_at.astimezone(UTC)

        lease_expires_at = attempt.lease_expires_at.astimezone(UTC)

        if (
            started_at < recovery_started_at
            or started_at > evaluation_time
            or lease_expires_at
            != min(
                started_at + RECOVERY_ATTEMPT_LEASE,
                deadline,
            )
            or evaluate_recovery_schedule(
                recovery_started_at=recovery_started_at,
                evaluation_time=started_at,
                attempts_used=number - 1,
                last_attempt_finished_at=previous_finished_at,
            )
            != "verify"
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_attempt_history",
            )

        finished_at = (
            None if attempt.finished_at is None else attempt.finished_at.astimezone(UTC)
        )

        if attempt.status == "running":
            valid_outcome = finished_at is None and attempt.error_code is None

        else:
            valid_outcome = (
                finished_at is not None
                and started_at <= finished_at <= evaluation_time
                and _valid_settlement(
                    attempt,
                    finished_at=finished_at,
                    lease_expires_at=lease_expires_at,
                )
            )

        if not valid_outcome or (
            number < len(attempts) and attempt.status not in RETRYABLE_ATTEMPT_STATUSES
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_attempt_history",
            )

        claim_tokens.add(attempt.claim_token)

        previous_finished_at = finished_at


class RecoveryAttemptRepository:
    def __init__(
        self,
        session: Session,
    ) -> None:
        self._session = session

    def _load_locked_recovery(
        self,
        execution_id: UUID,
        *,
        clock: Callable[[], datetime],
    ) -> tuple[
        RemediationExecution,
        RecoveryContext,
        Sequence[RemediationRecoveryAttempt],
        datetime,
    ]:
        execution = self._session.get(
            RemediationExecution,
            execution_id,
            with_for_update=True,
            populate_existing=True,
        )

        if execution is None:
            raise LookupError("Execution not found")

        if execution.status != "pending_recovery":
            raise ExecutionSafetyError(
                "execution_not_pending_recovery",
            )

        intent = self._session.get(
            RemediationResetIntent,
            execution_id,
            populate_existing=True,
        )

        context = reconstruct_recovery_context(
            execution=execution,
            intent=intent,
        )

        statement = (
            select(RemediationRecoveryAttempt)
            .where(
                RemediationRecoveryAttempt.execution_id == execution_id,
            )
            .order_by(
                RemediationRecoveryAttempt.attempt_number,
            )
            .with_for_update()
            .execution_options(
                populate_existing=True,
            )
        )

        attempts = self._session.scalars(
            statement,
        ).all()

        evaluation_time = clock()

        if not _is_aware_datetime(evaluation_time):
            raise ExecutionSafetyError(
                "invalid_recovery_timestamp",
            )

        evaluation_time = evaluation_time.astimezone(UTC)

        recovery_started_at = context.recovery_started_at.astimezone(UTC)

        if evaluation_time < recovery_started_at:
            raise ExecutionSafetyError(
                "invalid_recovery_timestamp",
            )

        _validate_attempt_history(
            context=context,
            attempts=attempts,
            evaluation_time=evaluation_time,
        )

        return (
            execution,
            context,
            attempts,
            evaluation_time,
        )

    def _require_active_claim(
        self,
        *,
        claim: RecoveryClaim,
        clock: Callable[[], datetime],
    ) -> tuple[
        RemediationExecution,
        RemediationRecoveryAttempt,
        datetime,
    ]:
        if (
            not isinstance(claim, RecoveryClaim)
            or not isinstance(
                claim.context,
                RecoveryContext,
            )
            or not isinstance(
                claim.context.execution_id,
                UUID,
            )
            or type(claim.attempt_number) is not int
            or not isinstance(claim.claim_token, UUID)
            or not _is_aware_datetime(claim.started_at)
            or not _is_aware_datetime(
                claim.lease_expires_at,
            )
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_claim",
            )

        (
            execution,
            context,
            attempts,
            evaluation_time,
        ) = self._load_locked_recovery(
            claim.context.execution_id,
            clock=clock,
        )

        if not attempts or context != claim.context:
            raise ExecutionSafetyError(
                "recovery_claim_mismatch",
            )

        attempt = attempts[-1]

        if (
            attempt.attempt_number != claim.attempt_number
            or attempt.claim_token != claim.claim_token
            or attempt.started_at != claim.started_at
            or attempt.lease_expires_at != claim.lease_expires_at
        ):
            raise ExecutionSafetyError(
                "recovery_claim_mismatch",
            )

        if attempt.status != "running":
            raise ExecutionSafetyError(
                "recovery_attempt_not_running",
            )

        if evaluation_time >= attempt.lease_expires_at:
            raise ExecutionSafetyError(
                "recovery_attempt_lease_expired",
            )

        return (
            execution,
            attempt,
            evaluation_time,
        )

    def reserve(
        self,
        execution_id: UUID,
        *,
        clock: Callable[[], datetime],
    ) -> RecoveryClaim:
        (
            _,
            context,
            attempts,
            evaluation_time,
        ) = self._load_locked_recovery(
            execution_id,
            clock=clock,
        )

        recovery_started_at = context.recovery_started_at.astimezone(UTC)

        latest_attempt = attempts[-1] if attempts else None

        if latest_attempt is not None:
            if latest_attempt.status == "running":
                error_code = (
                    "recovery_attempt_in_progress"
                    if evaluation_time < latest_attempt.lease_expires_at
                    else "recovery_attempt_lease_expired"
                )

                raise ExecutionSafetyError(
                    error_code,
                )

            if latest_attempt.status not in RETRYABLE_ATTEMPT_STATUSES:
                raise ExecutionSafetyError(
                    "recovery_attempt_history_terminal",
                )

        decision = evaluate_recovery_schedule(
            recovery_started_at=recovery_started_at,
            evaluation_time=evaluation_time,
            attempts_used=len(attempts),
            last_attempt_finished_at=(
                latest_attempt.finished_at if latest_attempt is not None else None
            ),
        )

        if decision != "verify":
            raise ExecutionSafetyError(
                RECOVERY_SCHEDULE_ERRORS[decision],
            )

        lease_expires_at = min(
            evaluation_time + RECOVERY_ATTEMPT_LEASE,
            recovery_started_at + MAX_RECOVERY_DURATION,
        )

        claim = RecoveryClaim(
            context=context,
            attempt_number=len(attempts) + 1,
            claim_token=uuid4(),
            started_at=evaluation_time,
            lease_expires_at=lease_expires_at,
        )

        attempt = RemediationRecoveryAttempt(
            execution_id=execution_id,
            attempt_number=claim.attempt_number,
            claim_token=claim.claim_token,
            status="running",
            started_at=claim.started_at,
            lease_expires_at=claim.lease_expires_at,
            finished_at=None,
            error_code=None,
        )

        self._session.add(attempt)

        self._session.flush()

        return claim

    def record_failure(
        self,
        *,
        claim: RecoveryClaim,
        error_code: object,
        clock: Callable[[], datetime],
    ) -> RecoveryFailureDecision:
        (
            execution,
            attempt,
            finished_at,
        ) = self._require_active_claim(
            claim=claim,
            clock=clock,
        )

        decision = classify_recovery_failure(
            error_code=error_code,
        )

        persisted_error = (
            error_code
            if type(error_code) is str and error_code in PERSISTABLE_RECOVERY_ERRORS
            else "unclassified_recovery_failure"
        )

        attempt.status = decision
        attempt.finished_at = finished_at
        attempt.error_code = persisted_error

        if decision != "retry":
            execution.status = "indeterminate"
            execution.finished_at = finished_at
            execution.error_code = persisted_error

        self._session.flush()

        return decision

    def record_success(
        self,
        *,
        claim: RecoveryClaim,
        evidence: RecoveryEvidence,
        clock: Callable[[], datetime],
    ) -> None:
        (
            execution,
            attempt,
            finished_at,
        ) = self._require_active_claim(
            claim=claim,
            clock=clock,
        )

        if not isinstance(
            evidence,
            RecoveryEvidence,
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_evidence",
            )

        if not _is_aware_datetime(
            evidence.evaluation_time,
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_timestamp",
            )

        started_at = attempt.started_at.astimezone(
            UTC,
        )

        earliest_query_time = started_at.replace(
            microsecond=(started_at.microsecond // 1000 * 1000),
        )

        if evidence.evaluation_time < earliest_query_time:
            raise ExecutionSafetyError(
                "invalid_recovery_timestamp",
            )

        verification_result = ExecutionRepository(
            self._session,
        ).prepare_verified_recovery(
            execution.id,
            expected_context=claim.context,
            evidence=evidence,
            clock=lambda: finished_at,
        )

        execution.status = "succeeded"
        execution.finished_at = finished_at
        execution.error_code = None
        execution.verification_result = verification_result

        self._session.flush()

        attempt.status = "succeeded"
        attempt.finished_at = finished_at
        attempt.error_code = None

        self._session.flush()

    def reconcile_expired_attempt(
        self,
        execution_id: UUID,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        (
            _,
            _,
            attempts,
            evaluation_time,
        ) = self._load_locked_recovery(
            execution_id,
            clock=clock,
        )

        if not attempts or attempts[-1].status != "running":
            raise ExecutionSafetyError(
                "recovery_attempt_not_running",
            )

        attempt = attempts[-1]

        if evaluation_time < attempt.lease_expires_at:
            raise ExecutionSafetyError(
                "recovery_attempt_in_progress",
            )

        attempt.status = "interrupted"
        attempt.finished_at = evaluation_time
        attempt.error_code = "recovery_attempt_interrupted"

        self._session.flush()

    def finalize_exhausted_recovery(
        self,
        execution_id: UUID,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        (
            execution,
            context,
            attempts,
            evaluation_time,
        ) = self._load_locked_recovery(
            execution_id,
            clock=clock,
        )

        latest_attempt = attempts[-1] if attempts else None

        if latest_attempt is not None:
            if latest_attempt.status == "running":
                error_code = (
                    "recovery_attempt_in_progress"
                    if evaluation_time < latest_attempt.lease_expires_at
                    else "recovery_attempt_lease_expired"
                )

                raise ExecutionSafetyError(
                    error_code,
                )

            if latest_attempt.status not in RETRYABLE_ATTEMPT_STATUSES:
                raise ExecutionSafetyError(
                    "recovery_attempt_history_terminal",
                )

        decision = evaluate_recovery_schedule(
            recovery_started_at=(context.recovery_started_at),
            evaluation_time=evaluation_time,
            attempts_used=len(attempts),
            last_attempt_finished_at=(
                latest_attempt.finished_at if latest_attempt is not None else None
            ),
        )

        if decision not in (
            "deadline_exceeded",
            "attempts_exhausted",
        ):
            raise ExecutionSafetyError(
                "recovery_budget_not_exhausted",
            )

        execution.status = "indeterminate"
        execution.finished_at = evaluation_time
        execution.error_code = RECOVERY_SCHEDULE_ERRORS[decision]

        self._session.flush()
