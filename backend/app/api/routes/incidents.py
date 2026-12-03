from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
)
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_database_session
from app.api.operator_auth import require_operator
from app.models.incident import Incident
from app.schemas.incident import (
    IncidentListResponse,
    IncidentResponse,
    IncidentStatus,
)

router = APIRouter(
    prefix="/incidents",
    tags=["Incidents"],
    dependencies=[Depends(require_operator)],
)


def get_incident_session(
    request: Request,
) -> Iterator[Session]:
    if (
        getattr(
            request.app.state,
            "session_factory",
            None,
        )
        is None
    ):
        raise HTTPException(
            status_code=503,
            detail="Incident data unavailable",
        )

    yield from get_database_session(request)


@router.get(
    "",
    response_model=IncidentListResponse,
)
def list_incidents(
    session: Annotated[
        Session,
        Depends(get_incident_session),
    ],
    incident_status: Annotated[
        IncidentStatus | None,
        Query(alias="status"),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=100),
    ] = 20,
    offset: Annotated[
        int,
        Query(ge=0),
    ] = 0,
) -> IncidentListResponse:
    statement = select(Incident)

    if incident_status is not None:
        statement = statement.where(Incident.status == incident_status)

    statement = (
        statement.order_by(
            Incident.created_at.desc(),
            Incident.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )

    try:
        incidents = session.scalars(statement).all()

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Incident data unavailable",
        ) from None

    return IncidentListResponse(
        items=[IncidentResponse.model_validate(incident) for incident in incidents],
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{incident_id}",
    response_model=IncidentResponse,
)
def retrieve_incident(
    incident_id: UUID,
    session: Annotated[
        Session,
        Depends(get_incident_session),
    ],
) -> IncidentResponse:
    try:
        incident = session.get(
            Incident,
            incident_id,
        )

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Incident data unavailable",
        ) from None

    if incident is None:
        raise HTTPException(
            status_code=404,
            detail="Incident not found",
        )

    return IncidentResponse.model_validate(incident)
