from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
)
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents.config import LLMSettings
from app.agents.llm import create_llm
from app.api.dependencies import get_database_session
from app.api.operator_auth import require_operator
from app.models.remediation import RemediationAttempt
from app.remediation.planner import RemediationPlanner
from app.remediation.service import RemediationService
from app.schemas.remediation import (
    RemediationCreatedResponse,
    RemediationResponse,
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
