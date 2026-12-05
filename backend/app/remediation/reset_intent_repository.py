from datetime import datetime
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.execution_repository import ExecutionConflictError
from app.remediation.execution_safety import (
    validate_reset_readiness,
)
from app.remediation.reset_evidence import (
    ResetEvidence,
    validate_reset_intent_evidence,
)


class ResetIntentRepository:
    def __init__(
        self,
        session: Session,
    ) -> None:
        self._session = session

    def record_intent(
        self,
        execution_id: UUID,
        *,
        evidence: ResetEvidence,
        intended_at: datetime,
    ) -> UUID:
        execution = self._session.get(
            RemediationExecution,
            execution_id,
            with_for_update=True,
            populate_existing=True,
        )

        if execution is None:
            raise LookupError("Execution not found")

        action_index = validate_reset_readiness(
            execution,
        )

        fault = validate_reset_intent_evidence(
            started_at=execution.started_at,
            evidence=evidence,
            intended_at=intended_at,
        )

        statement = (
            insert(RemediationResetIntent)
            .values(
                execution_id=execution.id,
                action_index=action_index,
                fault_instance_id=fault.instance_id,
                fault_generation=fault.generation,
                fault_mode=fault.mode,
                fault_changed_at=fault.changed_at,
                evidence_evaluated_at=evidence.evaluation_time,
                scraped_at=evidence.scraped_at,
                intended_at=intended_at,
                evidence_snapshot={
                    "target_instance": evidence.target_instance,
                    "minimum_sample_count": (evidence.minimum_sample_count),
                    "availability": evidence.availability,
                    "request_rate": evidence.request_rate,
                    "error_rate_percent": (evidence.error_rate_percent),
                    "p95_latency_seconds": (evidence.p95_latency_seconds),
                },
            )
            .on_conflict_do_nothing()
            .returning(RemediationResetIntent.execution_id)
        )

        reserved_execution_id = self._session.execute(statement).scalar_one_or_none()

        if reserved_execution_id is None:
            raise ExecutionConflictError("Reset intention already reserved")

        return reserved_execution_id
