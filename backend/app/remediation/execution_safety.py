from datetime import datetime, timedelta
from json import dumps

from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
    validate_report_evidence,
)
from app.models import (
    Incident,
    Investigation,
    RemediationApproval,
    RemediationAttempt,
    RemediationExecution,
    RemediationResetIntent,
)
from app.remediation.fault_client import FaultState
from app.remediation.integrity import (
    FINGERPRINT_VERSION,
    compute_review_fingerprint,
)
from app.remediation.policy import (
    RemediationPolicyEngine,
    RemediationPolicyError,
)
from app.remediation.schemas import RemediationPlan

MAX_APPROVAL_AGE = timedelta(minutes=10)
MAX_INVESTIGATION_AGE = timedelta(minutes=15)

FAULT_INCIDENT_COMPATIBILITY = {
    "error_rate": "elevated_error_rate",
    "dependency_failure": "elevated_error_rate",
    "high_latency": "high_latency",
}


class ExecutionSafetyError(RuntimeError):
    def __init__(
        self,
        code: str,
    ) -> None:
        self.code = code
        super().__init__(code)


def validate_execution_eligibility(
    *,
    incident: Incident,
    investigation: Investigation,
    attempt: RemediationAttempt,
    approval: RemediationApproval | None,
    review_fingerprint: str,
) -> RemediationPlan:
    if attempt.status != "planned" or attempt.plan is None:
        raise ExecutionSafetyError("attempt_not_eligible")

    if attempt.investigation_id != investigation.id:
        raise ExecutionSafetyError("investigation_mismatch")

    if investigation.incident_id != incident.id:
        raise ExecutionSafetyError("incident_mismatch")

    if incident.status not in ("open", "investigating"):
        raise ExecutionSafetyError("incident_not_active")

    if incident.service_name != "demo-api":
        raise ExecutionSafetyError("unsupported_service")

    if investigation.status != "completed":
        raise ExecutionSafetyError("investigation_not_eligible")

    try:
        current_fingerprint = compute_review_fingerprint(
            attempt=attempt,
            investigation=investigation,
        )

    except (ValueError, TypeError):
        raise ExecutionSafetyError("invalid_review_data") from None

    if review_fingerprint != current_fingerprint:
        raise ExecutionSafetyError("review_fingerprint_mismatch")

    try:
        context = IncidentContext.model_validate(
            investigation.incident_context,
        )

        report = InvestigationReport.model_validate(
            investigation.report,
        )

    except ValueError:
        raise ExecutionSafetyError("invalid_investigation") from None

    if (
        context.incident_id != incident.id
        or context.service_name != incident.service_name
        or context.incident_kind != incident.incident_kind
        or context.first_observed_at != incident.first_observed_at
        or incident.last_observed_at is None
        or incident.last_observed_at.utcoffset() is None
        or incident.last_observed_at < context.last_observed_at
    ):
        raise ExecutionSafetyError("incident_context_mismatch")

    if report.status != "completed":
        raise ExecutionSafetyError("investigation_not_eligible")

    try:
        evidence = tuple(
            EvidenceRecord.model_validate(record) for record in investigation.evidence
        )

        if not evidence:
            raise ValueError("Missing investigation evidence")

        validate_report_evidence(
            report,
            evidence,
        )

    except (ValueError, TypeError):
        raise ExecutionSafetyError("invalid_evidence") from None

    try:
        plan = RemediationPlan.model_validate(
            attempt.plan,
        )

    except ValueError:
        raise ExecutionSafetyError("invalid_plan") from None

    known_evidence_ids = {record.evidence_id for record in evidence}

    for action in plan.actions:
        if not set(action.evidence_ids).issubset(known_evidence_ids):
            raise ExecutionSafetyError("invalid_evidence")

    try:
        decision = RemediationPolicyEngine().evaluate(
            plan,
        )

    except RemediationPolicyError:
        raise ExecutionSafetyError("policy_rejected") from None

    if (
        attempt.risk_level != decision.risk_level
        or attempt.changes_state is not decision.changes_state
        or attempt.requires_approval is not decision.requires_approval
    ):
        raise ExecutionSafetyError("policy_metadata_mismatch")

    if decision.requires_approval:
        if approval is None:
            raise ExecutionSafetyError("approval_required")

        if approval.remediation_attempt_id != attempt.id:
            raise ExecutionSafetyError("approval_attempt_mismatch")

        if approval.decision != "approved":
            raise ExecutionSafetyError("approval_not_granted")

        if (
            approval.fingerprint_version != FINGERPRINT_VERSION
            or approval.review_fingerprint != current_fingerprint
        ):
            raise ExecutionSafetyError("approval_fingerprint_mismatch")

    elif approval is not None:
        raise ExecutionSafetyError("unexpected_approval")

    return plan


def _is_aware_datetime(value: datetime | None) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def validate_fault_authorization(
    *,
    incident: Incident,
    investigation: Investigation,
    attempt: RemediationAttempt,
    approval: RemediationApproval | None,
    review_fingerprint: str,
    current_fault: FaultState,
    evaluation_time: datetime,
) -> FaultState:
    validate_execution_eligibility(
        incident=incident,
        investigation=investigation,
        attempt=attempt,
        approval=approval,
        review_fingerprint=review_fingerprint,
    )

    if attempt.changes_state is not True or approval is None:
        raise ExecutionSafetyError("state_change_not_authorized")

    context = IncidentContext.model_validate(
        investigation.incident_context,
    )

    reviewed_fault = context.fault_state

    if reviewed_fault is None:
        raise ExecutionSafetyError("fault_binding_required")

    try:
        current_fault = FaultState.model_validate(
            current_fault,
        )

    except ValueError:
        raise ExecutionSafetyError("invalid_fault_state") from None

    if current_fault != reviewed_fault:
        raise ExecutionSafetyError("fault_episode_mismatch")

    if current_fault.mode == "normal":
        raise ExecutionSafetyError("fault_not_active")

    if current_fault.changed_at > context.first_observed_at:
        raise ExecutionSafetyError("fault_newer_than_incident")

    if FAULT_INCIDENT_COMPATIBILITY.get(current_fault.mode) != context.incident_kind:
        raise ExecutionSafetyError("fault_incident_mismatch")

    timestamps = (
        context.last_observed_at,
        incident.last_observed_at,
        investigation.created_at,
        attempt.created_at,
        approval.decided_at,
        evaluation_time,
    )

    if not all(_is_aware_datetime(timestamp) for timestamp in timestamps):
        raise ExecutionSafetyError("invalid_authorization_timestamps")

    if (
        not (
            context.last_observed_at
            <= investigation.created_at
            <= attempt.created_at
            <= approval.decided_at
            <= evaluation_time
        )
        or incident.last_observed_at > evaluation_time
    ):
        raise ExecutionSafetyError("invalid_authorization_timestamps")

    if evaluation_time - approval.decided_at > MAX_APPROVAL_AGE:
        raise ExecutionSafetyError("approval_expired")

    if evaluation_time - context.last_observed_at > MAX_INVESTIGATION_AGE:
        raise ExecutionSafetyError("investigation_expired")

    return reviewed_fault


def validate_reset_readiness(
    execution: RemediationExecution,
) -> int:
    if (
        execution.status != "running"
        or execution.changes_state is not True
        or execution.requires_approval is not True
        or execution.approval_id is None
        or not _is_aware_datetime(execution.started_at)
    ):
        raise ExecutionSafetyError("execution_not_ready_for_reset")

    return validate_reset_diagnostics(
        plan_snapshot=execution.plan_snapshot,
        results=execution.action_results,
    )


def validate_reset_diagnostics(
    *,
    plan_snapshot: dict,
    results: object,
) -> int:
    try:
        plan = RemediationPlan.model_validate(
            plan_snapshot,
        )

        policy = RemediationPolicyEngine().evaluate(
            plan,
        )

    except ValueError:
        raise ExecutionSafetyError("execution_not_ready_for_reset") from None

    actions = plan.actions

    action_index = len(actions) - 1

    if (
        not policy.changes_state
        or not policy.requires_approval
        or actions[-1].action != "reset_demo_fault"
        or not isinstance(results, list)
        or len(results) != action_index
    ):
        raise ExecutionSafetyError("execution_not_ready_for_reset")

    diagnostics = {}

    for action, result in zip(
        actions[:-1],
        results,
        strict=True,
    ):
        if (
            not isinstance(result, dict)
            or result.get("action") != action.action
            or result.get("status") != "succeeded"
            or result.get("error_code") is not None
        ):
            raise ExecutionSafetyError("execution_not_ready_for_reset")

        diagnostics[action.action] = result

    health_details = diagnostics["check_service_health"].get("details")

    metrics_details = diagnostics["inspect_service_metrics"].get("details")

    if (
        not isinstance(health_details, dict)
        or health_details.get("service_name") != "demo-api"
        or health_details.get("health_endpoint_ok") is not True
        or not isinstance(metrics_details, dict)
        or metrics_details.get("service_name") != "demo-api"
        or metrics_details.get("collection_status") != "available"
    ):
        raise ExecutionSafetyError("execution_not_ready_for_reset")

    return action_index


def validate_reset_acknowledgement_result(
    *,
    intent: RemediationResetIntent,
    result: dict,
) -> tuple[FaultState, FaultState]:
    if (
        not isinstance(result, dict)
        or result.get("action") != "reset_demo_fault"
        or result.get("status") != "succeeded"
        or result.get("error_code") is not None
    ):
        raise ValueError("Invalid reset acknowledgement result")

    details = result.get("details")

    if not isinstance(details, dict) or details.get("service_name") != "demo-api":
        raise ValueError("Invalid reset acknowledgement details")

    try:
        dumps(result, allow_nan=False)

        before = FaultState.model_validate_json(
            dumps(
                details.get("before"),
                allow_nan=False,
            ),
            strict=True,
        )

        after = FaultState.model_validate_json(
            dumps(
                details.get("after"),
                allow_nan=False,
            ),
            strict=True,
        )

    except (ValueError, TypeError, RecursionError):
        raise ValueError("Invalid reset acknowledgement fault state") from None

    if (
        details["before"] != before.model_dump(mode="json")
        or details["after"] != after.model_dump(mode="json")
        or before.instance_id != intent.fault_instance_id
        or before.generation != intent.fault_generation
        or before.mode != intent.fault_mode
        or before.mode == "normal"
        or before.changed_at != intent.fault_changed_at
    ):
        raise ValueError("Original fault does not match reset intention")

    if (
        after.instance_id != before.instance_id
        or after.generation != before.generation + 1
        or after.mode != "normal"
        or after.changed_at < before.changed_at
        or after.changed_at < intent.evidence_evaluated_at
    ):
        raise ValueError("Acknowledged fault does not match reset intention")

    return before, after
