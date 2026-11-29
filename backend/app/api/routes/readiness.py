from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import session_scope

router = APIRouter()


@router.get(
    "/ready",
    responses={
        503: {"description": "Database is not ready"},
    },
)
def readiness(request: Request) -> JSONResponse:
    factory = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    database_status = "not_configured"

    if factory is not None:
        try:
            with session_scope(factory) as session:
                result = session.execute(text("SELECT 1")).scalar_one()

            database_status = "available" if result == 1 else "unavailable"
        except SQLAlchemyError:
            database_status = "unavailable"

    is_ready = database_status == "available"

    return JSONResponse(
        status_code=(
            status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
        content={
            "status": "ready" if is_ready else "not_ready",
            "service": "opspilot-api",
            "database": database_status,
        },
    )
