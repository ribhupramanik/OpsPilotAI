from collections.abc import Iterator

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import session_scope


def get_database_session(request: Request) -> Iterator[Session]:
    factory = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    if factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured",
        )

    with session_scope(factory) as session:
        yield session
