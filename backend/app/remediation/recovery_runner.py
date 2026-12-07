import logging
import math
from collections.abc import Callable
from threading import Event
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import session_scope
from app.remediation.execution_read_repository import (
    MAX_RECOVERY_BATCH_SIZE,
    ExecutionReadRepository,
)
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.reconciliation_service import (
    RecoveryReconciliationService,
)

logger = logging.getLogger("opspilot.recovery")

DEFAULT_RECOVERY_INTERVAL_SECONDS = 5.0
MIN_RECOVERY_INTERVAL_SECONDS = 1.0
MAX_RECOVERY_INTERVAL_SECONDS = 300.0
DEFAULT_RECOVERY_WORKER_BATCH_SIZE = 10


class RecoveryRunner:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        reconciliation_service: RecoveryReconciliationService,
        batch_size: int = DEFAULT_RECOVERY_WORKER_BATCH_SIZE,
        interval_seconds: float = DEFAULT_RECOVERY_INTERVAL_SECONDS,
    ) -> None:
        if (
            isinstance(interval_seconds, bool)
            or not isinstance(interval_seconds, (int, float))
            or not math.isfinite(interval_seconds)
            or not (
                MIN_RECOVERY_INTERVAL_SECONDS
                <= interval_seconds
                <= MAX_RECOVERY_INTERVAL_SECONDS
            )
        ):
            raise ValueError("Invalid recovery polling interval")

        if (
            type(batch_size) is not int
            or not 1 <= batch_size <= MAX_RECOVERY_BATCH_SIZE
        ):
            raise ValueError("Invalid recovery candidate batch size")

        self._session_factory = session_factory
        self._reconciliation_service = reconciliation_service
        self._batch_size = batch_size
        self._interval_seconds = float(interval_seconds)
        self._cursor: UUID | None = None

    def run_once(
        self,
        stop_event: Event,
    ) -> None:
        if stop_event.is_set():
            return

        with session_scope(self._session_factory) as session:
            repository = ExecutionReadRepository(session)

            execution_ids = repository.list_pending_recovery_ids(
                limit=self._batch_size,
                after_id=self._cursor,
            )

        for execution_id in execution_ids:
            if stop_event.is_set():
                return

            try:
                outcome = self._reconciliation_service.reconcile(
                    execution_id,
                )

            except (
                LookupError,
                SQLAlchemyError,
                ExecutionSafetyError,
            ):
                logger.warning(
                    "Recovery candidate reconciliation failed",
                    extra={
                        "event": "recovery_candidate_failed",
                        "execution_id": str(execution_id),
                    },
                )

            else:
                logger.info(
                    "Recovery reconciliation completed: outcome=%s",
                    outcome,
                    extra={
                        "event": "recovery_candidate_completed",
                        "execution_id": str(execution_id),
                    },
                )

            self._cursor = execution_id

        if len(execution_ids) < self._batch_size:
            self._cursor = None

    def run_forever(
        self,
        stop_event: Event,
    ) -> None:
        while not stop_event.is_set():
            try:
                self.run_once(stop_event)

            except SQLAlchemyError:
                logger.warning(
                    "Recovery polling cycle failed due to a database error",
                    extra={
                        "event": "recovery_cycle_failed",
                    },
                )

            if stop_event.wait(self._interval_seconds):
                return
