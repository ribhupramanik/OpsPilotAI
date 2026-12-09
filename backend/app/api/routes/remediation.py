from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
)
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents.config import LLMSettings
from app.agents.llm import create_llm
from app.api.dependencies import get_database_session
from app.api.operator_auth import require_operator
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.remediation.planner import RemediationPlanner
from app.remediation.service import RemediationService
from app.schemas.remediation import (
    RemediationCreatedResponse,
    RemediationListResponse,
    RemediationResponse,
    RemediationStatus,
    RemediationSummaryResponse,
)

router = APIRouter(
    tags=["Remediation"],
    dependencies=[Depends(require_operator)],
)


def get_remediation_session(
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
            detail="Remediation data unavailable",
        )

    yield from get_database_session(request)


def get_remediation_service(
    request: Request,
    investigation_id: UUID,
) -> RemediationService:
    factory = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    if factory is None:
        raise HTTPException(
            status_code=503,
            detail="Remediation data unavailable",
        )

    try:
        llm_settings = LLMSettings()

    except ValidationError:
        raise HTTPException(
            status_code=503,
            detail="Remediation service unavailable",
        ) from None

    model = create_llm(llm_settings)

    planner = RemediationPlanner(
        model=model,
    )

    return RemediationService(
        planner=planner,
        session_factory=factory,
        model_name=llm_settings.model,
    )


@router.post(
    "/investigations/{investigation_id}/remediation-attempts",
    response_model=RemediationCreatedResponse,
    status_code=201,
)
def create_remediation_attempt(
    investigation_id: UUID,
    response: Response,
    service: Annotated[
        RemediationService,
        Depends(get_remediation_service),
    ],
) -> RemediationCreatedResponse:
    try:
        attempt_id = service.run(investigation_id)

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Investigation not found",
        ) from None

    except ValueError:
        raise HTTPException(
            status_code=409,
            detail=("Investigation is not eligible for remediation planning"),
        ) from None

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Remediation data unavailable",
        ) from None

    response.headers["Location"] = f"/remediation-attempts/{attempt_id}"

    return RemediationCreatedResponse(
        attempt_id=attempt_id,
    )


@router.get(
    "/remediation-attempts",
    response_model=RemediationListResponse,
)
def list_remediation_attempts(
    response: Response,
    session: Annotated[
        Session,
        Depends(get_remediation_session),
    ],
    investigation_id: Annotated[
        UUID | None,
        Query(),
    ] = None,
    remediation_status: Annotated[
        RemediationStatus | None,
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
) -> RemediationListResponse:
    statement = (
        select(
            RemediationAttempt.id,
            RemediationAttempt.investigation_id,
            Investigation.incident_id,
            Incident.title.label("incident_title"),
            Incident.service_name,
            RemediationAttempt.model_name,
            RemediationAttempt.status,
            RemediationAttempt.risk_level,
            RemediationAttempt.changes_state,
            RemediationAttempt.requires_approval,
            RemediationAttempt.created_at,
        )
        .select_from(RemediationAttempt)
        .join(
            Investigation,
            Investigation.id == RemediationAttempt.investigation_id,
        )
        .join(
            Incident,
            Incident.id == Investigation.incident_id,
        )
    )

    if investigation_id is not None:
        statement = statement.where(
            RemediationAttempt.investigation_id == investigation_id,
        )

    if remediation_status is not None:
        statement = statement.where(
            RemediationAttempt.status == remediation_status,
        )

    statement = (
        statement.order_by(
            RemediationAttempt.created_at.desc(),
            RemediationAttempt.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )

    try:
        attempts = session.execute(statement).all()

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Remediation data unavailable",
        ) from None

    response.headers["Cache-Control"] = "no-store"

    return RemediationListResponse(
        items=[
            RemediationSummaryResponse.model_validate(attempt) for attempt in attempts
        ],
        limit=limit,
        offset=offset,
    )


@router.get(
    "/remediation-attempts/{attempt_id}",
    response_model=RemediationResponse,
)
def retrieve_remediation_attempt(
    attempt_id: UUID,
    session: Annotated[
        Session,
        Depends(get_remediation_session),
    ],
) -> RemediationResponse:
    try:
        attempt = session.get(
            RemediationAttempt,
            attempt_id,
        )

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Remediation data unavailable",
        ) from None

    if attempt is None:
        raise HTTPException(
            status_code=404,
            detail="Remediation attempt not found",
        )

    return RemediationResponse.model_validate(attempt)
