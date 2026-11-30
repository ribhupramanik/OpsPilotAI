from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import session_scope

router = APIRouter()


@router.get(
    "/ready",
    responses={503: {"description": "Application dependencies are not ready"}},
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

    redis_client = getattr(
        request.app.state,
        "redis_client",
        None,
    )

    redis_enabled = request.app.state.settings.redis_enabled or redis_client is not None

    redis_status = "disabled"

    if redis_enabled:
        redis_status = "unavailable"

        if redis_client is not None:
            try:
                redis_status = (
                    "available" if redis_client.ping() is True else "unavailable"
                )

            except RedisError:
                redis_status = "unavailable"

    is_ready = database_status == "available" and redis_status in (
        "disabled",
        "available",
    )

    content = {
        "status": "ready" if is_ready else "not_ready",
        "service": "opspilot-api",
        "database": database_status,
    }

    if redis_enabled:
        content["redis"] = redis_status

    return JSONResponse(
        status_code=(
            status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
        content=content,
    )
