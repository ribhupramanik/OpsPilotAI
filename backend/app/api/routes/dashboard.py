from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
)
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_database_session
from app.api.operator_auth import require_operator
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.models.remediation_approval import RemediationApproval
from app.models.remediation_execution import RemediationExecution
from app.schemas.dashboard import (
    DashboardSummaryResponse,
    IncidentActivityPoint,
)

router = APIRouter(
    prefix="/dashboard",
    tags=["Dashboard"],
    dependencies=[Depends(require_operator)],
)

ACTIVE_INCIDENT_STATUSES = ("open", "investigating")


def get_dashboard_session(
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
            detail="Dashboard data unavailable",
        )

    yield from get_database_session(request)


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
)
def get_dashboard_summary(
    response: Response,
    session: Annotated[
        Session,
        Depends(get_dashboard_session),
    ],
) -> DashboardSummaryResponse:
    generated_at = datetime.now(UTC)

    activity_dates = [
        generated_at.date() - timedelta(days=6 - index) for index in range(7)
    ]

    active_incidents = (
        select(func.count())
        .select_from(Incident)
        .where(
            Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
        )
        .scalar_subquery()
    )

    approval_exists = (
        select(RemediationApproval.id)
        .where(
            RemediationApproval.remediation_attempt_id == RemediationAttempt.id,
        )
        .exists()
    )

    pending_approvals = (
        select(func.count())
        .select_from(RemediationAttempt)
        .join(
            Investigation,
            Investigation.id == RemediationAttempt.investigation_id,
        )
        .join(
            Incident,
            Incident.id == Investigation.incident_id,
        )
        .where(
            RemediationAttempt.status == "planned",
            RemediationAttempt.requires_approval.is_(True),
            Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
            ~approval_exists,
        )
        .scalar_subquery()
    )

    active_recoveries = (
        select(func.count())
        .select_from(RemediationExecution)
        .where(
            RemediationExecution.status == "pending_recovery",
        )
        .scalar_subquery()
    )

    daily_counts = []

    for activity_date in activity_dates:
        day_start = datetime.combine(
            activity_date,
            time.min,
            tzinfo=UTC,
        )

        day_end = day_start + timedelta(days=1)

        daily_count = (
            select(func.count())
            .select_from(Incident)
            .where(
                Incident.created_at >= day_start,
                Incident.created_at < day_end,
            )
            .scalar_subquery()
        )

        daily_counts.append(daily_count)

    statement = select(
        active_incidents,
        pending_approvals,
        active_recoveries,
        *daily_counts,
    )

    try:
        result = session.execute(statement).one()

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Dashboard data unavailable",
        ) from None

    response.headers["Cache-Control"] = "no-store"

    return DashboardSummaryResponse(
        active_incidents=result[0],
        pending_approvals=result[1],
        active_recoveries=result[2],
        incident_activity=[
            IncidentActivityPoint(
                date=activity_date,
                count=count,
            )
            for activity_date, count in zip(
                activity_dates,
                result[3:],
                strict=True,
            )
        ],
        generated_at=generated_at,
    )
