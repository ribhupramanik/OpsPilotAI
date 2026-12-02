from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import case, func, text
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
