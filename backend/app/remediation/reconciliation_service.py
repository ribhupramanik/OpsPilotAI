from collections.abc import Callable
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.database import session_scope
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.recovery_attempt_repository import (
    RecoveryAttemptRepository,
)

ReconciliationResult = Literal[
    "waiting_for_window",
    "waiting_for_retry",
    "in_progress",
    "interrupted",
    "retry",
    "succeeded",
    "indeterminate",
    "manual_review",
]


class RecoveryReconciliationService:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        dispatcher: ActionDispatcher,
        clock: Callable[[], datetime],
    ) -> None:
        self._session_factory = session_factory
        self._dispatcher = dispatcher
        self._clock = clock

    def reconcile(
        self,
        execution_id: UUID,
    ) -> ReconciliationResult:
        with session_scope(
            self._session_factory,
        ) as session:
            repository = RecoveryAttemptRepository(
                session,
            )

            try:
                claim = repository.reserve(
                    execution_id,
                    clock=self._clock,
                )

            except ExecutionSafetyError as error:
                if error.code == "recovery_window_incomplete":
                    return "waiting_for_window"

                if error.code == "recovery_retry_not_due":
                    return "waiting_for_retry"

                if error.code == "recovery_attempt_in_progress":
                    return "in_progress"

                if error.code == "recovery_attempt_lease_expired":
                    repository.reconcile_expired_attempt(
                        execution_id,
                        clock=self._clock,
                    )

                    session.commit()

                    return "interrupted"

                if error.code in (
                    "recovery_deadline_exceeded",
                    "recovery_attempts_exhausted",
                ):
                    repository.finalize_exhausted_recovery(
                        execution_id,
                        clock=self._clock,
                    )

                    session.commit()

                    return "indeterminate"

                raise

            session.commit()

        context = claim.context

        try:
            evidence = self._dispatcher.verify_recovery(
                reset_evidence=context.reset_evidence,
                acknowledged_fault=context.acknowledged_fault,
                acknowledgement_received_at=(context.acknowledgement_received_at),
                clock=self._clock,
            )

        except ExecutionSafetyError as error:
            with session_scope(
                self._session_factory,
            ) as session:
                repository = RecoveryAttemptRepository(
                    session,
                )

                decision = repository.record_failure(
                    claim=claim,
                    error_code=error.code,
                    clock=self._clock,
                )

                session.commit()

            return decision

        with session_scope(
            self._session_factory,
        ) as session:
            repository = RecoveryAttemptRepository(
                session,
            )

            repository.record_success(
                claim=claim,
                evidence=evidence,
                clock=self._clock,
            )

            session.commit()

        return "succeeded"
