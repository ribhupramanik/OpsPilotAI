from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationRecoveryAttempt,
)

DEFAULT_RECOVERY_BATCH_SIZE = 50
MAX_RECOVERY_BATCH_SIZE = 100


class ExecutionReadRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_execution(
        self,
        execution_id: UUID,
    ) -> RemediationExecution | None:
        return self._session.get(
            RemediationExecution,
            execution_id,
        )

    def get_execution_for_attempt(
        self,
        attempt_id: UUID,
    ) -> RemediationExecution | None:
        return self._session.scalar(
            select(RemediationExecution).where(
                RemediationExecution.remediation_attempt_id == attempt_id,
            ),
        )

    def list_recovery_attempts(
        self,
        execution_id: UUID,
    ) -> list[RemediationRecoveryAttempt]:
        execution = self.get_execution(
            execution_id,
        )

        if execution is None:
            raise LookupError("Execution not found")

        statement = (
            select(RemediationRecoveryAttempt)
            .where(
                RemediationRecoveryAttempt.execution_id == execution_id,
            )
            .order_by(
                RemediationRecoveryAttempt.attempt_number,
            )
        )

        return list(
            self._session.scalars(statement).all(),
        )

    def list_pending_recovery_ids(
        self,
        *,
        limit: int = DEFAULT_RECOVERY_BATCH_SIZE,
        after_id: UUID | None = None,
    ) -> list[UUID]:
        if type(limit) is not int or not 1 <= limit <= MAX_RECOVERY_BATCH_SIZE:
            raise ValueError(
                "Invalid recovery candidate batch size",
            )

        if after_id is not None and not isinstance(
            after_id,
            UUID,
        ):
            raise ValueError(
                "Invalid recovery candidate cursor",
            )

        statement = select(
            RemediationExecution.id,
        ).where(
            RemediationExecution.status == "pending_recovery",
        )

        if after_id is not None:
            statement = statement.where(
                RemediationExecution.id > after_id,
            )

        statement = statement.order_by(
            RemediationExecution.id,
        ).limit(limit)

        return list(
            self._session.scalars(statement).all(),
        )
