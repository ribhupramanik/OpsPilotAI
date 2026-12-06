from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.remediation.recovery_context import RecoveryContext

RECOVERY_ATTEMPT_LEASE = timedelta(seconds=60)


@dataclass(frozen=True, slots=True)
class RecoveryClaim:
    context: RecoveryContext
    attempt_number: int
    claim_token: UUID
    started_at: datetime
    lease_expires_at: datetime


class RecoveryAttemptRepository:
    def __init__(
        self,
        session: Session,
    ) -> None:
        self._session = session

    def reserve(
        self,
        execution_id: UUID,
        *,
        clock: Callable[[], datetime],
    ) -> RecoveryClaim:
        raise NotImplementedError
