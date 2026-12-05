from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import session_scope
from app.models import (
    Incident,
    Investigation,
    RemediationApproval,
    RemediationAttempt,
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_repository import ExecutionRepository
from app.remediation.execution_safety import (
    ExecutionSafetyError,
    validate_execution_eligibility,
    validate_fault_authorization,
)
from app.remediation.execution_schemas import ExecutionRequest
from app.remediation.fault_client import FaultStateError
from app.remediation.recovery_context import (
    RecoveryContext,
    reconstruct_recovery_context,
)
from app.remediation.recovery_evidence import (
    RecoveryEvidence,
    validate_recovery_evidence,
)
from app.remediation.reset_evidence import (
    ResetEvidence,
    validate_reset_evidence_freshness,
)
from app.remediation.reset_intent_repository import ResetIntentRepository


class ExecutionService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        dispatcher: ActionDispatcher,
        clock: Callable[[], datetime],
    ) -> None:
        self._session_factory = session_factory
        self._dispatcher = dispatcher
        self._clock = clock

    def prepare_recovery(
        self,
        *,
        execution_id: UUID,
    ) -> RecoveryContext:
        with session_scope(self._session_factory) as session:
            execution = session.get(
                RemediationExecution,
                execution_id,
                populate_existing=True,
            )

            if execution is None:
                raise LookupError("Execution not found")

            if execution.status != "pending_recovery":
                raise ExecutionSafetyError(
                    "execution_not_pending_recovery",
                )

            intent = session.get(
                RemediationResetIntent,
                execution_id,
                populate_existing=True,
            )

            context = reconstruct_recovery_context(
                execution=execution,
                intent=intent,
            )

        evaluation_time = self._clock()

        if (
            not isinstance(evaluation_time, datetime)
            or evaluation_time.utcoffset() is None
            or evaluation_time < context.recovery_started_at
        ):
            raise ExecutionSafetyError(
                "invalid_recovery_timestamp",
            )

        query_time = evaluation_time.astimezone(UTC)

        query_time = query_time.replace(
            microsecond=(query_time.microsecond // 1000 * 1000),
        )

        if query_time < context.earliest_verification_at:
            raise ExecutionSafetyError(
                "recovery_window_incomplete",
            )

        return context

    def _verify_recovery(
        self,
        *,
        execution_id: UUID,
    ) -> tuple[RecoveryContext, RecoveryEvidence, datetime]:
        context = self.prepare_recovery(
            execution_id=execution_id,
        )

        evidence = self._dispatcher.verify_recovery(
            reset_evidence=context.reset_evidence,
            acknowledged_fault=context.acknowledged_fault,
            acknowledgement_received_at=(context.acknowledgement_received_at),
            clock=self._clock,
        )

        completed_at = self._clock()

        validate_recovery_evidence(
            reset_evidence=context.reset_evidence,
            acknowledged_fault=context.acknowledged_fault,
            evidence=evidence,
            evaluation_time=completed_at,
        )

        if evidence.evaluation_time < context.earliest_verification_at:
            raise ExecutionSafetyError(
                "recovery_window_incomplete",
            )

        return context, evidence, completed_at

    def verify_recovery(
        self,
        *,
        execution_id: UUID,
    ) -> RecoveryEvidence:
        _, evidence, _ = self._verify_recovery(
            execution_id=execution_id,
        )

        return evidence

    def complete_recovery(
        self,
        *,
        execution_id: UUID,
    ) -> RecoveryEvidence:
        context, evidence, completed_at = self._verify_recovery(
            execution_id=execution_id,
        )

        def finalization_clock() -> datetime:
            finished_at = self._clock()

            if (
                not isinstance(finished_at, datetime)
                or finished_at.utcoffset() is None
                or finished_at < completed_at
            ):
                raise ExecutionSafetyError(
                    "invalid_recovery_timestamp",
                )

            return finished_at

        with session_scope(self._session_factory) as session:
            repository = ExecutionRepository(session)

            repository.finalize_verified_recovery(
                execution_id,
                expected_context=context,
                evidence=evidence,
                clock=finalization_clock,
            )

            session.commit()

        return evidence

    def run(
        self,
        *,
        attempt_id: UUID,
        request: ExecutionRequest,
        operator_id: str,
    ) -> UUID:
        request = ExecutionRequest.model_validate(
            request.model_dump(warnings=False),
        )

        with session_scope(self._session_factory) as session:
            (
                attempt,
                investigation,
                incident,
                approval,
            ) = self._load_authorization_records(
                session,
                attempt_id,
            )

            plan = validate_execution_eligibility(
                incident=incident,
                investigation=investigation,
                attempt=attempt,
                approval=approval,
                review_fingerprint=request.review_fingerprint,
            )
            repository = ExecutionRepository(session)

            reserved_approval_id = approval.id if approval is not None else None

            execution_id = repository.reserve(
                attempt=attempt,
                approval_id=reserved_approval_id,
                operator_id=operator_id,
                review_fingerprint=request.review_fingerprint,
            )

            repository.claim(
                execution_id,
                started_at=self._clock(),
            )

            session.commit()

        final_status = "succeeded"
        final_error_code = None

        for index, action in enumerate(plan.actions):
            acknowledgement_received_at = None

            if action.action == "reset_demo_fault":
                try:
                    current_fault = self._dispatcher.get_fault_state()

                    authorized_fault = validate_fault_authorization(
                        incident=incident,
                        investigation=investigation,
                        attempt=attempt,
                        approval=approval,
                        review_fingerprint=request.review_fingerprint,
                        current_fault=current_fault,
                        evaluation_time=self._clock(),
                    )

                    evidence = self._dispatcher.collect_reset_evidence(
                        authorized_fault=authorized_fault,
                        evaluation_time=self._clock(),
                    )

                    if not isinstance(evidence, ResetEvidence):
                        raise ExecutionSafetyError(
                            "invalid_reset_evidence",
                        )

                    if evidence.fault != authorized_fault:
                        raise ExecutionSafetyError(
                            "reset_evidence_fault_mismatch",
                        )

                    validate_reset_evidence_freshness(
                        evidence,
                        evaluation_time=self._clock(),
                    )

                    with session_scope(
                        self._session_factory,
                    ) as session:
                        try:
                            (
                                refreshed_attempt,
                                refreshed_investigation,
                                refreshed_incident,
                                refreshed_approval,
                            ) = self._load_authorization_records(
                                session,
                                attempt_id,
                            )

                        except LookupError:
                            raise ExecutionSafetyError(
                                "authorization_record_missing",
                            ) from None

                        validate_fault_authorization(
                            incident=refreshed_incident,
                            investigation=refreshed_investigation,
                            attempt=refreshed_attempt,
                            approval=refreshed_approval,
                            review_fingerprint=request.review_fingerprint,
                            current_fault=authorized_fault,
                            evaluation_time=self._clock(),
                        )

                        if (
                            refreshed_approval is None
                            or refreshed_approval.id != reserved_approval_id
                        ):
                            raise ExecutionSafetyError(
                                "approval_identity_mismatch",
                            )

                        intended_at = self._clock()

                        validate_reset_evidence_freshness(
                            evidence,
                            evaluation_time=intended_at,
                        )

                        intent_repository = ResetIntentRepository(
                            session,
                        )

                        intent_repository.record_intent(
                            execution_id,
                            evidence=evidence,
                            intended_at=intended_at,
                        )

                        session.commit()

                    post_commit_at = self._clock()

                    validate_reset_evidence_freshness(
                        evidence,
                        evaluation_time=post_commit_at,
                    )

                    if post_commit_at < intended_at:
                        raise ExecutionSafetyError(
                            "invalid_evidence_timestamp",
                        )

                    validate_fault_authorization(
                        incident=refreshed_incident,
                        investigation=refreshed_investigation,
                        attempt=refreshed_attempt,
                        approval=refreshed_approval,
                        review_fingerprint=request.review_fingerprint,
                        current_fault=authorized_fault,
                        evaluation_time=post_commit_at,
                    )

                except (ExecutionSafetyError, FaultStateError) as exc:
                    result = {
                        "action": action.action,
                        "status": "blocked",
                        "error_code": exc.code,
                        "details": {
                            "service_name": action.target_service,
                        },
                    }

                else:
                    with session_scope(
                        self._session_factory,
                    ) as session:
                        try:
                            try:
                                (
                                    dispatch_attempt,
                                    dispatch_investigation,
                                    dispatch_incident,
                                    dispatch_approval,
                                ) = self._load_authorization_records(
                                    session,
                                    attempt_id,
                                )

                            except LookupError:
                                raise ExecutionSafetyError(
                                    "authorization_record_missing",
                                ) from None

                            dispatch_at = self._clock()

                            validate_reset_evidence_freshness(
                                evidence,
                                evaluation_time=dispatch_at,
                            )

                            if dispatch_at < post_commit_at:
                                raise ExecutionSafetyError(
                                    "invalid_evidence_timestamp",
                                )

                            validate_fault_authorization(
                                incident=dispatch_incident,
                                investigation=dispatch_investigation,
                                attempt=dispatch_attempt,
                                approval=dispatch_approval,
                                review_fingerprint=request.review_fingerprint,
                                current_fault=authorized_fault,
                                evaluation_time=dispatch_at,
                            )

                            if (
                                dispatch_approval is None
                                or dispatch_approval.id != reserved_approval_id
                            ):
                                raise ExecutionSafetyError(
                                    "approval_identity_mismatch",
                                )

                        except (ExecutionSafetyError, FaultStateError) as exc:
                            session.rollback()

                            result = {
                                "action": action.action,
                                "status": "blocked",
                                "error_code": exc.code,
                                "details": {
                                    "service_name": action.target_service,
                                },
                            }

                        else:
                            result = self._dispatcher.execute(
                                action,
                                evaluation_time=dispatch_at,
                                expected_fault=authorized_fault,
                            )

                            if (
                                isinstance(result, dict)
                                and result.get("status") == "succeeded"
                            ):
                                acknowledgement_received_at = self._clock()

                                if (
                                    not isinstance(
                                        acknowledgement_received_at,
                                        datetime,
                                    )
                                    or acknowledgement_received_at.utcoffset() is None
                                    or acknowledgement_received_at < dispatch_at
                                ):
                                    raise ExecutionSafetyError(
                                        "invalid_reset_acknowledgement_timestamp",
                                    )

                            session.commit()

            else:
                result = self._dispatcher.execute(
                    action,
                    evaluation_time=self._clock(),
                )

            self._validate_action_result(
                result=result,
                expected_action=action.action,
            )

            with session_scope(self._session_factory) as session:
                repository = ExecutionRepository(session)

                if (
                    action.action == "reset_demo_fault"
                    and result["status"] == "succeeded"
                ):
                    repository.record_reset_acknowledgement(
                        execution_id,
                        action_index=index,
                        result=result,
                        acknowledgement_received_at=(acknowledgement_received_at),
                    )

                    session.commit()

                    return execution_id

                repository.record_action_result(
                    execution_id,
                    action_index=index,
                    result=result,
                )

                session.commit()

            if result["status"] != "succeeded":
                final_status = result["status"]
                final_error_code = result["error_code"]

                break

        with session_scope(self._session_factory) as session:
            repository = ExecutionRepository(session)

            repository.finish(
                execution_id,
                status=final_status,
                finished_at=self._clock(),
                error_code=final_error_code,
                verification_result=None,
            )

            session.commit()

        return execution_id

    @staticmethod
    def _load_authorization_records(
        session: Session,
        attempt_id: UUID,
    ) -> tuple[
        RemediationAttempt,
        Investigation,
        Incident,
        RemediationApproval | None,
    ]:
        attempt = session.get(
            RemediationAttempt,
            attempt_id,
            with_for_update=True,
            populate_existing=True,
        )

        if attempt is None:
            raise LookupError("Remediation attempt not found")

        investigation = session.get(
            Investigation,
            attempt.investigation_id,
            with_for_update=True,
            populate_existing=True,
        )

        if investigation is None:
            raise LookupError("Investigation not found")

        incident = session.get(
            Incident,
            investigation.incident_id,
            with_for_update=True,
            populate_existing=True,
        )

        if incident is None:
            raise LookupError("Incident not found")

        approval = session.scalar(
            select(RemediationApproval)
            .where(RemediationApproval.remediation_attempt_id == attempt.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        return attempt, investigation, incident, approval

    @staticmethod
    def _validate_action_result(
        *,
        result: dict,
        expected_action: str,
    ) -> None:
        if (
            not isinstance(result, dict)
            or result.get("action") != expected_action
            or result.get("status")
            not in (
                "succeeded",
                "failed",
                "blocked",
                "indeterminate",
            )
        ):
            raise ValueError("Invalid execution action result")

        error_code = result.get("error_code")

        if result["status"] == "succeeded":
            if error_code is not None:
                raise ValueError("Successful action cannot contain an error code")

        elif (
            not isinstance(error_code, str)
            or not error_code.strip()
            or error_code != error_code.strip()
            or len(error_code) > 50
            or not error_code.isprintable()
        ):
            raise ValueError("Unsuccessful action requires a valid error code")
