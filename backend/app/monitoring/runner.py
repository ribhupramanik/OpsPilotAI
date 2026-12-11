import logging
import math
from collections.abc import Callable
from threading import Event
from time import time

from sqlalchemy.exc import SQLAlchemyError

from app.monitoring.cycle import MonitoringCycle

logger = logging.getLogger("opspilot.monitoring")

DEFAULT_INTERVAL_SECONDS = 15.0
MIN_INTERVAL_SECONDS = 1.0
MAX_INTERVAL_SECONDS = 300.0


class MonitoringRunner:
    def __init__(
        self,
        *,
        cycle: MonitoringCycle,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
        clock: Callable[[], float] = time,
    ) -> None:
        if (
            isinstance(interval_seconds, bool)
            or not isinstance(interval_seconds, (int, float))
            or not math.isfinite(interval_seconds)
            or not (MIN_INTERVAL_SECONDS <= interval_seconds <= MAX_INTERVAL_SECONDS)
        ):
            raise ValueError("Invalid monitoring interval")

        self._cycle = cycle
        self._interval_seconds = float(interval_seconds)
        self._clock = clock

    def run_forever(
        self,
        stop_event: Event,
    ) -> None:
        while not stop_event.is_set():
            evaluation_time = self._clock()

            try:
                result = self._cycle.run_once(
                    evaluation_time=evaluation_time,
                )

            except SQLAlchemyError:
                logger.warning(
                    "Monitoring cycle failed due to a database error",
                    extra={
                        "event": "monitoring_cycle_failed",
                    },
                )

            else:
                logger.info(
                    "Monitoring cycle completed: "
                    "status=%s incidents=%d logs=%d "
                    "log_evidence_status=%s resolved=%d "
                    "resolved_ids=%s",
                    result.detection.status,
                    len(result.incident_ids),
                    len(result.logs),
                    result.log_evidence_status,
                    len(result.resolved_incident_ids),
                    ",".join(map(str, result.resolved_incident_ids)),
                    extra={
                        "event": "monitoring_cycle_completed",
                    },
                )

            if stop_event.wait(self._interval_seconds):
                return
