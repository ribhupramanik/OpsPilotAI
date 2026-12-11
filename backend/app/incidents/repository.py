from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import case, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.incidents.detector import (
    DetectionResult,
    IncidentCandidate,
)
from app.models.incident import (
    ACTIVE_INCIDENT_PREDICATE,
    Incident,
)
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.models.remediation_execution import RemediationExecution

RESOLVABLE_INCIDENT_KINDS = (
    "target_unavailable",
    "elevated_error_rate",
    "high_latency",
)

ACTIVE_INCIDENT_STATUSES = (
    "open",
    "investigating",
)

ACTIVE_EXECUTION_STATUSES = (
    "pending",
    "running",
    "pending_recovery",
)


class IncidentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def persist_detection(
        self,
        detection: DetectionResult,
    ) -> tuple[UUID, ...]:
        if not detection.findings:
            return ()

        observed_at = datetime.fromtimestamp(
            detection.evaluation_time,
            tz=UTC,
        )

        incident_ids = []

        for finding in detection.findings:
            incident_id = self._upsert_incident(
                detection.service_name,
                finding,
                observed_at,
            )

            incident_ids.append(incident_id)

        return tuple(incident_ids)

    def resolve_eligible_incidents(
        self,
        *,
        service_name: str,
        healthy_since: datetime,
    ) -> tuple[UUID, ...]:
        table = Incident.__table__

        investigations = Investigation.__table__
        attempts = RemediationAttempt.__table__
        executions = RemediationExecution.__table__

        criteria = (
            table.c.service_name == service_name,
            table.c.status.in_(ACTIVE_INCIDENT_STATUSES),
            table.c.incident_kind.in_(RESOLVABLE_INCIDENT_KINDS),
            table.c.last_observed_at < healthy_since,
        )

        selection = (
            select(table.c.id).where(*criteria).order_by(table.c.id).with_for_update()
        )

        candidate_ids = (
            self._session.execute(
                selection,
            )
            .scalars()
            .all()
        )

        if not candidate_ids:
            return ()

        active_execution = (
            select(executions.c.id)
            .select_from(
                executions.join(
                    attempts,
                    executions.c.remediation_attempt_id == attempts.c.id,
                ).join(
                    investigations,
                    attempts.c.investigation_id == investigations.c.id,
                )
            )
            .where(
                investigations.c.incident_id == table.c.id,
                executions.c.status.in_(ACTIVE_EXECUTION_STATUSES),
            )
            .correlate(table)
            .exists()
        )

        statement = (
            update(table)
            .where(
                table.c.id.in_(candidate_ids),
                *criteria,
                ~active_execution,
            )
            .values(status="resolved")
            .returning(table.c.id)
        )

        resolved_ids = (
            self._session.execute(
                statement,
            )
            .scalars()
            .all()
        )

        return tuple(resolved_ids)

    def _upsert_incident(
        self,
        service_name: str,
        finding: IncidentCandidate,
        observed_at: datetime,
    ) -> UUID:
        table = Incident.__table__

        title = f"{service_name}: {finding.kind.replace('_', ' ').capitalize()}"

        description = (
            f"{finding.metric} observed at "
            f"{finding.observed_value:g}; "
            f"detection threshold: {finding.threshold:g}"
        )

        statement = insert(table).values(
            title=title,
            description=description,
            service_name=service_name,
            incident_kind=finding.kind,
            severity=finding.severity,
            status="open",
            first_observed_at=observed_at,
            last_observed_at=observed_at,
        )

        excluded = statement.excluded

        statement = statement.on_conflict_do_update(
            index_elements=[
                table.c.service_name,
                table.c.incident_kind,
            ],
            index_where=text(ACTIVE_INCIDENT_PREDICATE),
            set_={
                "severity": case(
                    (
                        table.c.severity == "critical",
                        table.c.severity,
                    ),
                    else_=excluded.severity,
                ),
                "last_observed_at": func.greatest(
                    table.c.last_observed_at,
                    excluded.last_observed_at,
                ),
                "description": case(
                    (
                        excluded.last_observed_at >= table.c.last_observed_at,
                        excluded.description,
                    ),
                    else_=table.c.description,
                ),
            },
        ).returning(table.c.id)

        return self._session.execute(statement).scalar_one()
