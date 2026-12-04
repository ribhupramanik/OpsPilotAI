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
)
from app.remediation.integrity import (
    FINGERPRINT_VERSION,
    compute_review_fingerprint,
)
from app.remediation.policy import (
    RemediationPolicyEngine,
    RemediationPolicyError,
)
from app.remediation.schemas import RemediationPlan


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
