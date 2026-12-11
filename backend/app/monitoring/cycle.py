import math
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.core.database import session_scope
from app.incidents.detector import DetectionResult, IncidentDetector
from app.incidents.repository import IncidentRepository
from app.observability.loki import (
    LokiClient,
    LokiLogEntry,
    LokiQueryError,
)
from app.observability.metrics import (
    MetricsCollector,
    OperationalMetricsSnapshot,
)

LOG_WINDOW_SECONDS = 60
LOG_LIMIT = 100
NANOSECONDS_PER_SECOND = 1_000_000_000

INCIDENT_RESOLUTION_WINDOW_SECONDS = 60.0
MAX_HEALTHY_OBSERVATION_GAP_SECONDS = 30.0

LOG_QUERY = (
    '{service="demo-api",environment="sandbox"}'
    ' | json | path="/orders/{order_id}"'
    ' | __error__=""'
)

LogEvidenceStatus = Literal[
    "not_requested",
    "available",
    "no_data",
    "query_failed",
    "possibly_truncated",
]


@dataclass(frozen=True, slots=True)
class MonitoringResult:
    snapshot: OperationalMetricsSnapshot
    detection: DetectionResult
    incident_ids: tuple[UUID, ...]
    logs: tuple[LokiLogEntry, ...]
    log_evidence_status: LogEvidenceStatus
    resolution_candidate_since: float | None = None
    resolved_incident_ids: tuple[UUID, ...] = ()


class MonitoringCycle:
    def __init__(
        self,
        *,
        metrics_collector: MetricsCollector,
        incident_detector: IncidentDetector,
        loki_client: LokiClient,
        session_factory: sessionmaker[Session],
        interval_seconds: float = 15.0,
    ) -> None:
        if (
            isinstance(interval_seconds, bool)
            or not isinstance(interval_seconds, (int, float))
            or not math.isfinite(interval_seconds)
            or not 1.0 <= interval_seconds <= 300.0
        ):
            raise ValueError("Invalid monitoring interval")

        self._metrics_collector = metrics_collector
        self._incident_detector = incident_detector
        self._loki_client = loki_client
        self._session_factory = session_factory

        self._max_healthy_observation_gap = min(
            2.0 * interval_seconds,
            MAX_HEALTHY_OBSERVATION_GAP_SECONDS,
        )

        self._healthy_window: tuple[float, float] | None = None
        self._last_evaluation_time: float | None = None

    def run_once(
        self,
        *,
        evaluation_time: float,
    ) -> MonitoringResult:
        previous_window = self._healthy_window
        self._healthy_window = None

        if not math.isfinite(evaluation_time) or evaluation_time < 1e-9:
            raise ValueError("Invalid evaluation timestamp")

        is_new_observation = (
            self._last_evaluation_time is None
            or evaluation_time > self._last_evaluation_time
        )

        if is_new_observation:
            self._last_evaluation_time = evaluation_time

        snapshot = self._metrics_collector.collect(
            evaluation_time=evaluation_time,
        )

        detection = self._incident_detector.detect(snapshot)

        resolution_candidate_since = None
        next_healthy_window = None

        if (
            detection.status == "healthy"
            and detection.evaluation_time == evaluation_time
            and is_new_observation
        ):
            healthy_since = evaluation_time

            if previous_window is not None:
                previous_start, previous_observation = previous_window

                observation_gap = evaluation_time - previous_observation

                if observation_gap <= self._max_healthy_observation_gap:
                    healthy_since = previous_start

            next_healthy_window = (
                healthy_since,
                evaluation_time,
            )

            if evaluation_time - healthy_since >= INCIDENT_RESOLUTION_WINDOW_SECONDS:
                resolution_candidate_since = healthy_since

        if not detection.findings:
            resolved_incident_ids = ()

            if resolution_candidate_since is not None:
                with session_scope(self._session_factory) as session:
                    repository = IncidentRepository(session)

                    resolved_incident_ids = repository.resolve_eligible_incidents(
                        service_name=detection.service_name,
                        healthy_since=datetime.fromtimestamp(
                            resolution_candidate_since,
                            tz=UTC,
                        ),
                    )

                    session.commit()

            self._healthy_window = next_healthy_window

            return MonitoringResult(
                snapshot=snapshot,
                detection=detection,
                incident_ids=(),
                logs=(),
                log_evidence_status="not_requested",
                resolution_candidate_since=resolution_candidate_since,
                resolved_incident_ids=resolved_incident_ids,
            )

        logs, log_evidence_status = self._collect_logs(evaluation_time)

        with session_scope(self._session_factory) as session:
            repository = IncidentRepository(session)

            incident_ids = repository.persist_detection(detection)

            session.commit()

        return MonitoringResult(
            snapshot=snapshot,
            detection=detection,
            incident_ids=incident_ids,
            logs=logs,
            log_evidence_status=log_evidence_status,
        )

    def _collect_logs(
        self,
        evaluation_time: float,
    ) -> tuple[tuple[LokiLogEntry, ...], LogEvidenceStatus]:
        end_ns = int(Decimal(str(evaluation_time)) * NANOSECONDS_PER_SECOND)

        start_ns = max(
            0,
            end_ns - LOG_WINDOW_SECONDS * NANOSECONDS_PER_SECOND,
        )

        try:
            logs = tuple(
                self._loki_client.query_range(
                    LOG_QUERY,
                    start_ns=start_ns,
                    end_ns=end_ns,
                    limit=LOG_LIMIT,
                    direction="backward",
                )
            )

        except LokiQueryError:
            return (), "query_failed"

        if not logs:
            return (), "no_data"

        if len(logs) >= LOG_LIMIT:
            return logs, "possibly_truncated"

        return logs, "available"
