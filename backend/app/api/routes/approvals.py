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
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_database_session
from app.api.operator_auth import require_operator
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.models.remediation_approval import RemediationApproval
from app.remediation.approval_schemas import ApprovalRequest
from app.remediation.approval_service import (
    ApprovalConflictError,
    ApprovalService,
)
from app.remediation.integrity import (
    FINGERPRINT_VERSION,
    compute_review_fingerprint,
)
from app.schemas.approval import (
    ApprovalCreatedResponse,
    ApprovalResponse,
    RemediationReviewResponse,
)
from app.schemas.investigation import InvestigationResponse
from app.schemas.remediation import RemediationResponse

router = APIRouter(
    prefix="/remediation-attempts",
    tags=["Approvals"],
    dependencies=[Depends(require_operator)],
)


def get_review_session(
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
            detail="Remediation approval data unavailable",
        )

    yield from get_database_session(request)


def get_approval_service(
    request: Request,
    attempt_id: UUID,
) -> ApprovalService:
    factory = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    if factory is None:
        raise HTTPException(
            status_code=503,
            detail="Remediation approval data unavailable",
        )

    return ApprovalService(
        session_factory=factory,
    )


@router.get(
    "/{attempt_id}/review",
    response_model=RemediationReviewResponse,
)
def retrieve_remediation_review(
    attempt_id: UUID,
    response: Response,
    session: Annotated[
        Session,
        Depends(get_review_session),
    ],
) -> RemediationReviewResponse:
    statement = (
        select(
            RemediationAttempt,
            Investigation,
            RemediationApproval,
        )
        .select_from(RemediationAttempt)
        .join(
            Investigation,
            Investigation.id == RemediationAttempt.investigation_id,
        )
        .outerjoin(
            RemediationApproval,
            RemediationApproval.remediation_attempt_id == RemediationAttempt.id,
        )
        .where(
            RemediationAttempt.id == attempt_id,
        )
    )

    try:
        row = session.execute(statement).one_or_none()

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Remediation approval data unavailable",
        ) from None

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Remediation attempt not found",
        )

    attempt, investigation, approval = row

    if attempt.requires_approval is not True:
        raise HTTPException(
            status_code=409,
            detail="Remediation attempt is not eligible for review",
        )

    try:
        fingerprint = compute_review_fingerprint(
            attempt=attempt,
            investigation=investigation,
        )

    except ValueError:
        raise HTTPException(
            status_code=409,
            detail="Remediation attempt is not eligible for review",
        ) from None

    approval_response = None
    matches_current_review = None

    if approval is not None:
        approval_response = ApprovalResponse.model_validate(approval)

        matches_current_review = (
            approval.fingerprint_version == FINGERPRINT_VERSION
            and approval.review_fingerprint == fingerprint
        )

    response.headers["Cache-Control"] = "no-store"

    return RemediationReviewResponse(
        attempt=RemediationResponse.model_validate(attempt),
        investigation=InvestigationResponse.model_validate(investigation),
        review_fingerprint=fingerprint,
        fingerprint_version=FINGERPRINT_VERSION,
        approval=approval_response,
        approval_matches_current_review=matches_current_review,
    )


@router.post(
    "/{attempt_id}/approval",
    response_model=ApprovalCreatedResponse,
    status_code=201,
)
def record_remediation_approval(
    attempt_id: UUID,
    request: ApprovalRequest,
    reviewer_id: Annotated[
        str,
        Depends(require_operator),
    ],
    service: Annotated[
        ApprovalService,
        Depends(get_approval_service),
    ],
) -> ApprovalCreatedResponse:
    try:
        approval_id = service.decide(
            attempt_id=attempt_id,
            request=request,
            reviewer_id=reviewer_id,
        )

    except ApprovalConflictError:
        raise HTTPException(
            status_code=409,
            detail="Remediation approval conflict",
        ) from None

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Remediation attempt or investigation not found",
        ) from None

    except ValueError:
        raise HTTPException(
            status_code=409,
            detail="Remediation attempt is not eligible for approval",
        ) from None

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Remediation approval data unavailable",
        ) from None

    return ApprovalCreatedResponse(
        approval_id=approval_id,
    )
