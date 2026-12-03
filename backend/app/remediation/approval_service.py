from hmac import compare_digest
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
    validate_report_evidence,
)
from app.core.database import session_scope
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.models.remediation_approval import RemediationApproval
from app.remediation.approval_schemas import ApprovalRequest
from app.remediation.integrity import (
    FINGERPRINT_VERSION,
    compute_review_fingerprint,
)
from app.remediation.policy import RemediationPolicyEngine
from app.remediation.schemas import RemediationPlan


class ApprovalConflictError(RuntimeError):
    pass


class ApprovalService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
    ) -> None:
        self._session_factory = session_factory
        self._policy_engine = RemediationPolicyEngine()

    def decide(
        self,
        *,
        attempt_id: UUID,
        request: ApprovalRequest,
        reviewer_id: str,
    ) -> UUID:
        if (
            not isinstance(reviewer_id, str)
            or not reviewer_id.strip()
            or reviewer_id != reviewer_id.strip()
            or len(reviewer_id) > 255
        ):
            raise ValueError("Invalid reviewer identity")

        validated_request = ApprovalRequest.model_validate(
            request.model_dump(warnings=False)
        )

        with session_scope(self._session_factory) as session:
            attempt = session.get(
                RemediationAttempt,
                attempt_id,
                with_for_update=True,
            )

            if attempt is None:
                raise LookupError("Remediation attempt not found")

            investigation = session.get(
                Investigation,
                attempt.investigation_id,
                with_for_update=True,
            )

            if investigation is None:
                raise LookupError("Investigation not found")

            existing_decision = session.scalar(
                select(RemediationApproval.id).where(
                    RemediationApproval.remediation_attempt_id == attempt_id
                )
            )

            if existing_decision is not None:
                raise ApprovalConflictError(
                    "Remediation attempt already has a final decision"
                )

            current_fingerprint = compute_review_fingerprint(
                attempt=attempt,
                investigation=investigation,
            )

            if not compare_digest(
                validated_request.review_fingerprint,
                current_fingerprint,
            ):
                raise ApprovalConflictError("Remediation review fingerprint mismatch")

            self._validate_eligibility(
                attempt=attempt,
                investigation=investigation,
            )

            approval = RemediationApproval(
                id=uuid4(),
                remediation_attempt_id=attempt_id,
                reviewer_id=reviewer_id,
                decision=validated_request.decision,
                reason=validated_request.reason,
                review_fingerprint=current_fingerprint,
                fingerprint_version=FINGERPRINT_VERSION,
            )

            approval_id = approval.id

            session.add(approval)
            session.commit()

        return approval_id

    def _validate_eligibility(
        self,
        *,
        attempt: RemediationAttempt,
        investigation: Investigation,
    ) -> None:
        context = IncidentContext.model_validate(investigation.incident_context)

        report = InvestigationReport.model_validate(investigation.report)

        evidence = tuple(
            EvidenceRecord.model_validate(record) for record in investigation.evidence
        )

        if context.incident_id != investigation.incident_id:
            raise ValueError("Investigation incident context mismatch")

        if report.status != investigation.status:
            raise ValueError("Investigation report status mismatch")

        if report.status != "completed" or not evidence:
            raise ValueError("Insufficient investigation evidence")

        if context.service_name != "demo-api":
            raise ValueError("Unsupported remediation service")

        validate_report_evidence(report, evidence)

        plan = RemediationPlan.model_validate(attempt.plan)

        known_evidence_ids = {record.evidence_id for record in evidence}

        for action in plan.actions:
            if not set(action.evidence_ids).issubset(known_evidence_ids):
                raise ValueError("Unknown remediation evidence reference")

        decision = self._policy_engine.evaluate(plan)

        if (
            attempt.risk_level != decision.risk_level
            or attempt.changes_state is not decision.changes_state
            or attempt.requires_approval is not decision.requires_approval
        ):
            raise ValueError("Remediation policy metadata mismatch")

        if not decision.requires_approval:
            raise ValueError("Remediation plan does not require approval")
