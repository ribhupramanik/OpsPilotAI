from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.agents.graph import (
    MAX_TOOL_CALLS,
    InvestigationExecutionError,
)
from app.agents.schemas import (
    EvidenceRecord,
    IncidentContext,
    InvestigationReport,
    validate_report_evidence,
)
from app.agents.state import InvestigationState
from app.models.incident import Incident
from app.models.investigation import Investigation


class InvestigationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def load_context(
        self,
        incident_id: UUID,
    ) -> IncidentContext:
        incident = self._session.get(
            Incident,
            incident_id,
        )

        if incident is None:
            raise LookupError("Incident not found")

        if (
            incident.incident_kind is None
            or incident.first_observed_at is None
            or incident.last_observed_at is None
        ):
            raise ValueError("Incident lacks observation metadata")

        return IncidentContext(
            incident_id=incident.id,
            service_name=incident.service_name,
            incident_kind=incident.incident_kind,
            severity=incident.severity,
            title=incident.title,
            first_observed_at=incident.first_observed_at,
            last_observed_at=incident.last_observed_at,
        )

    def save_result(
        self,
        *,
        context: IncidentContext,
        state: InvestigationState,
        model_name: str,
    ) -> UUID:
        report = state["report"]
        tool_calls_used = state["tool_calls_used"]

        if (
            state["status"] not in ("completed", "insufficient_evidence")
            or state["incident_context"] != context
            or not isinstance(report, InvestigationReport)
            or report.status != state["status"]
            or type(tool_calls_used) is not int
            or not 0 <= tool_calls_used <= MAX_TOOL_CALLS
        ):
            raise ValueError("Invalid investigation result")

        report = InvestigationReport.model_validate(report.model_dump())

        evidence = [
            EvidenceRecord.model_validate(record.model_dump())
            for record in state["evidence"]
        ]

        validate_report_evidence(
            report,
            evidence,
        )

        investigation = Investigation(
            id=uuid4(),
            incident_id=context.incident_id,
            model_name=model_name,
            incident_context=context.model_dump(mode="json"),
            status=report.status,
            report=report.model_dump(mode="json"),
            evidence=[record.model_dump(mode="json") for record in evidence],
            tool_calls_used=tool_calls_used,
            error_code=None,
            error_stage=None,
        )

        self._session.add(investigation)

        return investigation.id

    def save_failure(
        self,
        *,
        context: IncidentContext,
        error: InvestigationExecutionError,
        model_name: str,
    ) -> UUID:
        investigation = Investigation(
            id=uuid4(),
            incident_id=context.incident_id,
            model_name=model_name,
            incident_context=context.model_dump(mode="json"),
            status="failed",
            report=None,
            evidence=[],
            tool_calls_used=None,
            error_code=error.code,
            error_stage=error.stage,
        )

        self._session.add(investigation)

        return investigation.id
