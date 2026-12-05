from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.models import (
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.execution_safety import (
    ExecutionSafetyError,
    validate_reset_acknowledgement_result,
    validate_reset_diagnostics,
)
from app.remediation.fault_client import FaultState
from app.remediation.recovery_evidence import MIN_RECOVERY_AGE
from app.remediation.reset_evidence import (
    ResetEvidence,
    validate_reset_intent_evidence,
)


@dataclass(frozen=True, slots=True)
class RecoveryContext:
    execution_id: UUID
    reset_evidence: ResetEvidence
    acknowledged_fault: FaultState
    acknowledgement_received_at: datetime

    @property
    def recovery_started_at(self) -> datetime:
        return max(
            self.acknowledged_fault.changed_at,
            self.acknowledgement_received_at,
        )

    @property
    def earliest_verification_at(self) -> datetime:
        return self.recovery_started_at + MIN_RECOVERY_AGE


def reconstruct_recovery_context(
    *,
    execution: RemediationExecution,
    intent: RemediationResetIntent,
) -> RecoveryContext:
    if not isinstance(execution, RemediationExecution) or not isinstance(
        intent, RemediationResetIntent
    ):
        raise ExecutionSafetyError("invalid_recovery_context")

    try:
        if (
            execution.status != "pending_recovery"
            or not isinstance(execution.id, UUID)
            or execution.changes_state is not True
            or execution.requires_approval is not True
            or execution.approval_id is None
            or execution.finished_at is not None
            or execution.error_code is not None
            or execution.verification_result is not None
            or intent.execution_id != execution.id
        ):
            raise ValueError("Invalid recovery execution")

        timestamps = (
            execution.created_at,
            execution.started_at,
            intent.fault_changed_at,
            intent.scraped_at,
            intent.evidence_evaluated_at,
            intent.intended_at,
            execution.acknowledgement_received_at,
        )

        if not all(
            isinstance(timestamp, datetime) and timestamp.utcoffset() is not None
            for timestamp in timestamps
        ):
            raise ValueError("Invalid recovery timestamps")

        if not (
            execution.created_at
            <= execution.started_at
            <= intent.evidence_evaluated_at
            <= intent.intended_at
            <= execution.acknowledgement_received_at
        ):
            raise ValueError("Invalid recovery timestamp ordering")

        results = execution.action_results

        if not isinstance(results, list) or not results:
            raise ValueError("Missing recovery action history")

        action_index = validate_reset_diagnostics(
            plan_snapshot=execution.plan_snapshot,
            results=results[:-1],
        )

        if (
            type(intent.action_index) is not int
            or intent.action_index != action_index
            or type(intent.fault_generation) is not int
            or not isinstance(intent.fault_instance_id, UUID)
        ):
            raise ValueError("Invalid recovery intent binding")

        original_fault, acknowledged_fault = validate_reset_acknowledgement_result(
            intent=intent,
            result=results[-1],
        )

        snapshot = intent.evidence_snapshot

        if not isinstance(snapshot, dict):
            raise ValueError("Invalid reset evidence snapshot")

        reset_evidence = ResetEvidence(
            fault=original_fault,
            evaluation_time=intent.evidence_evaluated_at,
            scraped_at=intent.scraped_at,
            **snapshot,
        )

        validate_reset_intent_evidence(
            started_at=execution.started_at,
            evidence=reset_evidence,
            intended_at=intent.intended_at,
        )

        context = RecoveryContext(
            execution_id=execution.id,
            reset_evidence=reset_evidence,
            acknowledged_fault=acknowledged_fault,
            acknowledgement_received_at=(execution.acknowledgement_received_at),
        )

        _ = context.earliest_verification_at

    except (
        ExecutionSafetyError,
        ValueError,
        TypeError,
        OverflowError,
    ):
        raise ExecutionSafetyError("invalid_recovery_context") from None

    return context
