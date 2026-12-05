from collections.abc import Callable
from copy import deepcopy
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.remediation import RemediationAttempt
from app.models.remediation_execution import RemediationExecution
from app.models.remediation_reset_intent import RemediationResetIntent
from app.remediation.execution_safety import (
    ExecutionSafetyError,
    validate_reset_acknowledgement_result,
    validate_reset_readiness,
)
from app.remediation.execution_schemas import (
    ExecutionRequest,
    validate_execution_transition,
)
from app.remediation.integrity import FINGERPRINT_VERSION
from app.remediation.recovery_context import (
    RecoveryContext,
    reconstruct_recovery_context,
)
from app.remediation.recovery_evidence import (
    RecoveryEvidence,
    validate_recovery_evidence,
)
from app.remediation.schemas import RemediationPlan

TERMINAL_EXECUTION_STATUSES = (
    "succeeded",
    "failed",
    "blocked",
    "indeterminate",
)


class ExecutionConflictError(RuntimeError):
    pass


class ExecutionRepository:
    def __init__(
        self,
        session: Session,
    ) -> None:
        self._session = session

    def _get_for_update(
        self,
        execution_id: UUID,
    ) -> RemediationExecution:
        execution = self._session.get(
            RemediationExecution,
            execution_id,
            with_for_update=True,
            populate_existing=True,
        )

        if execution is None:
            raise LookupError("Execution not found")

        return execution

    def reserve(
        self,
        *,
        attempt: RemediationAttempt,
        approval_id: UUID | None,
        operator_id: str,
        review_fingerprint: str,
    ) -> UUID:
        if attempt.status != "planned" or attempt.plan is None:
            raise ValueError("Remediation attempt is not eligible for execution")

        if (
            type(attempt.changes_state) is not bool
            or type(attempt.requires_approval) is not bool
            or (attempt.changes_state and not attempt.requires_approval)
        ):
            raise ValueError("Invalid execution policy metadata")

        if attempt.requires_approval != (approval_id is not None):
            raise ValueError("Invalid execution approval reference")

        if (
            not isinstance(operator_id, str)
            or not operator_id.strip()
            or operator_id != operator_id.strip()
            or len(operator_id) > 255
            or not operator_id.isprintable()
        ):
            raise ValueError("Invalid execution operator identity")

        request = ExecutionRequest(
            review_fingerprint=review_fingerprint,
        )

        RemediationPlan.model_validate(attempt.plan)

        statement = (
            insert(RemediationExecution)
            .values(
                id=uuid4(),
                remediation_attempt_id=attempt.id,
                approval_id=approval_id,
                operator_id=operator_id,
                review_fingerprint=request.review_fingerprint,
                fingerprint_version=FINGERPRINT_VERSION,
                status="pending",
                plan_snapshot=deepcopy(attempt.plan),
                changes_state=attempt.changes_state,
                requires_approval=attempt.requires_approval,
                action_results=[],
            )
            .on_conflict_do_nothing(
                index_elements=["remediation_attempt_id"],
            )
            .returning(RemediationExecution.id)
        )

        execution_id = self._session.execute(statement).scalar_one_or_none()

        if execution_id is None:
            raise ExecutionConflictError("Remediation attempt already has an execution")

        return execution_id

    def claim(
        self,
        execution_id: UUID,
        *,
        started_at: datetime,
    ) -> RemediationExecution:
        execution = self._get_for_update(execution_id)

        if execution.status != "pending":
            raise ExecutionConflictError("Execution is not pending")

        validate_execution_transition(
            execution.status,
            "running",
        )

        execution.status = "running"
        execution.started_at = started_at

        self._session.flush()

        return execution

    def record_action_result(
        self,
        execution_id: UUID,
        *,
        action_index: int,
        result: dict,
    ) -> None:
        execution = self._get_for_update(execution_id)

        if execution.status != "running":
            raise ExecutionConflictError("Execution is not running")

        actions = execution.plan_snapshot["actions"]
        results = execution.action_results

        if (
            type(action_index) is not int
            or action_index != len(results)
            or action_index >= len(actions)
        ):
            raise ExecutionConflictError("Unexpected execution action index")

        if any(previous["status"] != "succeeded" for previous in results):
            raise ExecutionConflictError("Previous execution action did not succeed")

        if (
            not isinstance(result, dict)
            or result.get("action") != actions[action_index]["action"]
            or result.get("status") not in TERMINAL_EXECUTION_STATUSES
        ):
            raise ValueError("Invalid execution action result")

        if result["action"] == "reset_demo_fault" and result["status"] == "succeeded":
            raise ValueError("Successful reset requires acknowledgement persistence")

        execution.action_results = [
            *results,
            deepcopy(result),
        ]

        self._session.flush()

    def record_reset_acknowledgement(
        self,
        execution_id: UUID,
        *,
        action_index: int,
        result: dict,
        acknowledgement_received_at: datetime,
    ) -> None:
        execution = self._get_for_update(execution_id)

        if execution.status != "running":
            raise ExecutionConflictError("Execution is not running")

        if (
            execution.acknowledgement_received_at is not None
            or execution.verification_result is not None
            or execution.finished_at is not None
            or execution.error_code is not None
        ):
            raise ExecutionConflictError(
                "Execution already contains recovery or terminal context"
            )

        try:
            expected_action_index = validate_reset_readiness(
                execution,
            )

        except ExecutionSafetyError as error:
            raise ExecutionConflictError(
                "Execution is not ready for reset acknowledgement"
            ) from error

        if type(action_index) is not int or action_index != expected_action_index:
            raise ExecutionConflictError(
                "Unexpected reset acknowledgement action index"
            )

        intent = self._session.get(
            RemediationResetIntent,
            execution_id,
            populate_existing=True,
        )

        if intent is None:
            raise ExecutionConflictError("Reset intention not found")

        if intent.execution_id != execution.id or intent.action_index != action_index:
            raise ExecutionConflictError("Reset intention does not match execution")

        timestamps = (
            execution.started_at,
            intent.evidence_evaluated_at,
            intent.intended_at,
            acknowledgement_received_at,
        )

        if not all(
            isinstance(timestamp, datetime) and timestamp.utcoffset() is not None
            for timestamp in timestamps
        ):
            raise ValueError("Invalid reset acknowledgement timestamp")

        if not (
            execution.started_at
            <= intent.evidence_evaluated_at
            <= intent.intended_at
            <= acknowledgement_received_at
        ):
            raise ValueError("Invalid reset acknowledgement timestamp ordering")

        validate_reset_acknowledgement_result(
            intent=intent,
            result=result,
        )

        validate_execution_transition(
            execution.status,
            "pending_recovery",
        )

        execution.action_results = [
            *execution.action_results,
            deepcopy(result),
        ]

        execution.acknowledgement_received_at = acknowledgement_received_at

        execution.status = "pending_recovery"

        self._session.flush()

    def finalize_verified_recovery(
        self,
        execution_id: UUID,
        *,
        expected_context: RecoveryContext,
        evidence: RecoveryEvidence,
        clock: Callable[[], datetime],
    ) -> None:
        execution = self._get_for_update(execution_id)

        if execution.status != "pending_recovery":
            raise ExecutionConflictError(
                "Execution is not pending recovery",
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

        if not isinstance(expected_context, RecoveryContext):
            raise ExecutionSafetyError(
                "invalid_recovery_context",
            )

        if context != expected_context:
            raise ExecutionSafetyError(
                "recovery_context_changed",
            )

        finished_at = clock()

        validate_recovery_evidence(
            reset_evidence=context.reset_evidence,
            acknowledged_fault=context.acknowledged_fault,
            evidence=evidence,
            evaluation_time=finished_at,
        )

        if evidence.evaluation_time < context.earliest_verification_at:
            raise ExecutionSafetyError(
                "recovery_window_incomplete",
            )

        validate_execution_transition(
            execution.status,
            "succeeded",
        )

        verification_result = {
            "status": "verified",
            "evidence": {
                "fault": context.acknowledged_fault.model_dump(
                    mode="json",
                ),
                "evaluation_time": (evidence.evaluation_time.isoformat()),
                "scraped_at": evidence.scraped_at.isoformat(),
                "target_instance": evidence.target_instance,
                "minimum_sample_count": (evidence.minimum_sample_count),
                "health_endpoint_ok": (evidence.health_endpoint_ok),
                "availability": evidence.availability,
                "request_rate": evidence.request_rate,
                "error_rate_percent": (evidence.error_rate_percent),
                "p95_latency_seconds": (evidence.p95_latency_seconds),
            },
        }

        execution.status = "succeeded"
        execution.finished_at = finished_at
        execution.error_code = None
        execution.verification_result = verification_result

        self._session.flush()

    def finish(
        self,
        execution_id: UUID,
        *,
        status: str,
        finished_at: datetime,
        error_code: str | None = None,
        verification_result: dict | None = None,
    ) -> None:
        if status not in TERMINAL_EXECUTION_STATUSES:
            raise ValueError("Execution destination must be terminal")

        execution = self._get_for_update(execution_id)

        try:
            validate_execution_transition(
                execution.status,
                status,
            )

        except ValueError as error:
            raise ExecutionConflictError(
                "Invalid execution state transition"
            ) from error

        if verification_result is not None and not isinstance(
            verification_result, dict
        ):
            raise ValueError("Invalid execution verification result")

        if execution.status == "pending" and verification_result is not None:
            raise ValueError("Pending execution cannot contain verification results")

        if status == "succeeded":
            actions = execution.plan_snapshot["actions"]
            results = execution.action_results

            if (
                error_code is not None
                or len(results) != len(actions)
                or any(result["status"] != "succeeded" for result in results)
            ):
                raise ValueError("Execution has not completed successfully")

            if execution.changes_state:
                raise ValueError(
                    "State-changing execution requires "
                    "specialized recovery finalization"
                )

        elif (
            not isinstance(error_code, str)
            or not error_code.strip()
            or error_code != error_code.strip()
            or len(error_code) > 50
            or not error_code.isprintable()
        ):
            raise ValueError("Unsuccessful execution requires a valid error code")

        execution.status = status
        execution.finished_at = finished_at
        execution.error_code = error_code
        execution.verification_result = deepcopy(verification_result)

        self._session.flush()
