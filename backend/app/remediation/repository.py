from dataclasses import dataclass
from typing import get_args
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
    validate_report_evidence,
)
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.remediation.planner import (
    PlanningErrorCode,
    RemediationAbstention,
    RemediationPlanningError,
)
from app.remediation.policy import RemediationPolicyEngine
from app.remediation.schemas import (
    RemediationPlan,
    RemediationProposal,
)


@dataclass(frozen=True, slots=True)
class RemediationInputs:
    context: IncidentContext
    report: InvestigationReport
    evidence: tuple[EvidenceRecord, ...]


class RemediationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._policy_engine = RemediationPolicyEngine()

    def _get_investigation(
        self,
        investigation_id: UUID,
    ) -> Investigation:
        investigation = self._session.get(
            Investigation,
            investigation_id,
        )

        if investigation is None:
            raise LookupError("Investigation not found")

        return investigation

    def load_inputs(
        self,
        investigation_id: UUID,
    ) -> RemediationInputs:
        investigation = self._get_investigation(investigation_id)

        if investigation.status not in (
            "completed",
            "insufficient_evidence",
        ):
            raise ValueError("Investigation is not eligible for remediation planning")

        context = IncidentContext.model_validate(investigation.incident_context)

        report = InvestigationReport.model_validate(investigation.report)

        evidence = tuple(
            EvidenceRecord.model_validate(record) for record in investigation.evidence
        )

        if context.incident_id != investigation.incident_id:
            raise ValueError("Investigation incident context mismatch")

        if report.status != investigation.status:
            raise ValueError("Investigation report status mismatch")

        validate_report_evidence(report, evidence)

        return RemediationInputs(
            context=context,
            report=report,
            evidence=evidence,
        )

    def save_result(
        self,
        *,
        investigation_id: UUID,
        model_name: str,
        result: RemediationPlan | RemediationAbstention,
    ) -> UUID:
        inputs = self.load_inputs(investigation_id)

        if inputs.report.status != "completed" or not inputs.evidence:
            raise ValueError("Insufficient evidence for remediation planning")

        if inputs.context.service_name != "demo-api":
            raise ValueError("Unsupported remediation service")

        attempt = RemediationAttempt(
            id=uuid4(),
            investigation_id=investigation_id,
            model_name=model_name,
        )

        if isinstance(result, RemediationPlan):
            plan = RemediationPlan.model_validate(result.model_dump(warnings=False))

            known_evidence_ids = {record.evidence_id for record in inputs.evidence}

            for action in plan.actions:
                if not set(action.evidence_ids).issubset(known_evidence_ids):
                    raise ValueError("Unknown remediation evidence reference")

            decision = self._policy_engine.evaluate(plan)

            attempt.status = "planned"
            attempt.plan = plan.model_dump(mode="json")
            attempt.risk_level = decision.risk_level
            attempt.changes_state = decision.changes_state
            attempt.requires_approval = decision.requires_approval

        elif isinstance(result, RemediationAbstention):
            proposal = RemediationProposal.model_validate(
                {
                    "summary": result.summary,
                    "actions": [],
                    "limitations": result.limitations,
                }
            )

            attempt.status = "abstained"
            attempt.abstention = proposal.model_dump(
                mode="json",
                exclude={"actions"},
            )

        else:
            raise ValueError("Unsupported remediation result type")

        self._session.add(attempt)

        return attempt.id

    def save_failure(
        self,
        *,
        investigation_id: UUID,
        model_name: str,
        error: RemediationPlanningError,
    ) -> UUID:
        self._get_investigation(investigation_id)

        if error.code not in get_args(PlanningErrorCode):
            raise ValueError("Unsupported remediation planning error code")

        attempt = RemediationAttempt(
            id=uuid4(),
            investigation_id=investigation_id,
            model_name=model_name,
            status="failed",
            error_code=error.code,
        )

        self._session.add(attempt)

        return attempt.id
