import math
from dataclasses import dataclass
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


class MonitoringCycle:
    def __init__(
        self,
        *,
        metrics_collector: MetricsCollector,
        incident_detector: IncidentDetector,
        loki_client: LokiClient,
        session_factory: sessionmaker[Session],
    ) -> None:
        self._metrics_collector = metrics_collector
        self._incident_detector = incident_detector
        self._loki_client = loki_client
        self._session_factory = session_factory

    def run_once(
        self,
        *,
        evaluation_time: float,
    ) -> MonitoringResult:
        if not math.isfinite(evaluation_time) or evaluation_time < 1e-9:
            raise ValueError("Invalid evaluation timestamp")

        snapshot = self._metrics_collector.collect(
            evaluation_time=evaluation_time,
        )

        detection = self._incident_detector.detect(snapshot)

        if not detection.findings:
            return MonitoringResult(
                snapshot=snapshot,
                detection=detection,
                incident_ids=(),
                logs=(),
                log_evidence_status="not_requested",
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
