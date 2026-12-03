from hmac import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)

operator_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="OperatorBearer",
)


def require_operator(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(operator_bearer),
    ],
    settings: Annotated[
        OperatorSettings,
        Depends(get_operator_settings),
    ],
) -> str:
    if settings.token is None or settings.reviewer_id is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Operator authentication unavailable",
        )

    if credentials is None or not compare_digest(
        credentials.credentials.encode("utf-8"),
        settings.token.get_secret_value().encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid operator credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return settings.reviewer_id
