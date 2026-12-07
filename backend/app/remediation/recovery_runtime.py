import signal
from datetime import UTC, datetime
from threading import Event

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.agents.tools import InvestigationTools
from app.core.config import PROJECT_ROOT, Settings
from app.core.database import (
    create_database_engine,
    create_session_factory,
)
from app.core.database_config import DatabaseSettings
from app.core.logging import configure_logging
from app.core.service_endpoints import ServiceEndpoints
from app.observability.loki import LokiClient
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_read_repository import (
    MAX_RECOVERY_BATCH_SIZE,
)
from app.remediation.fault_client import FaultControlClient
from app.remediation.fault_config import FaultCaptureSettings
from app.remediation.reconciliation_service import (
    RecoveryReconciliationService,
)
from app.remediation.recovery_runner import (
    DEFAULT_RECOVERY_INTERVAL_SECONDS,
    DEFAULT_RECOVERY_WORKER_BATCH_SIZE,
    MAX_RECOVERY_INTERVAL_SECONDS,
    MIN_RECOVERY_INTERVAL_SECONDS,
    RecoveryRunner,
)


class RecoverySettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_RECOVERY_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    interval_seconds: float = Field(
        default=DEFAULT_RECOVERY_INTERVAL_SECONDS,
        ge=MIN_RECOVERY_INTERVAL_SECONDS,
        le=MAX_RECOVERY_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )

    batch_size: int = Field(
        default=DEFAULT_RECOVERY_WORKER_BATCH_SIZE,
        ge=1,
        le=MAX_RECOVERY_BATCH_SIZE,
    )

    http_timeout_seconds: float = Field(
        default=5.0,
        ge=1.0,
        le=10.0,
        allow_inf_nan=False,
    )


def run_recovery(
    *,
    settings: RecoverySettings,
    database_settings: DatabaseSettings,
    fault_settings: FaultCaptureSettings,
    stop_event: Event,
) -> None:
    if not database_settings.app_password.get_secret_value().strip():
        raise ValueError(
            "Database application password must not be blank",
        )

    if fault_settings.fault_token is None:
        raise ValueError(
            "Recovery requires a fault control token",
        )

    endpoints = ServiceEndpoints()

    engine = create_database_engine(database_settings)

    try:
        session_factory = create_session_factory(engine)

        with (
            httpx.Client(
                base_url=endpoints.demo_url,
                timeout=settings.http_timeout_seconds,
                trust_env=False,
                follow_redirects=False,
            ) as demo_http,
            httpx.Client(
                base_url=endpoints.prometheus_url,
                timeout=settings.http_timeout_seconds,
                trust_env=False,
                follow_redirects=False,
            ) as prometheus_http,
            httpx.Client(
                base_url=endpoints.loki_url,
                timeout=settings.http_timeout_seconds,
                trust_env=False,
                follow_redirects=False,
            ) as loki_http,
        ):
            prometheus_client = PrometheusClient(
                prometheus_http,
            )

            metrics_collector = MetricsCollector(
                prometheus_client,
            )

            investigation_tools = InvestigationTools(
                metrics_collector=metrics_collector,
                loki_client=LokiClient(loki_http),
            )

            fault_client = FaultControlClient(
                demo_http=demo_http,
                fault_token=(fault_settings.fault_token.get_secret_value()),
            )

            dispatcher = ActionDispatcher(
                demo_http=demo_http,
                metrics_collector=metrics_collector,
                investigation_tools=investigation_tools,
                fault_client=fault_client,
                prometheus_client=prometheus_client,
            )

            reconciliation_service = RecoveryReconciliationService(
                session_factory=session_factory,
                dispatcher=dispatcher,
                clock=lambda: datetime.now(UTC),
            )

            runner = RecoveryRunner(
                session_factory=session_factory,
                reconciliation_service=reconciliation_service,
                batch_size=settings.batch_size,
                interval_seconds=settings.interval_seconds,
            )

            runner.run_forever(stop_event)

    finally:
        engine.dispose()


def main() -> None:
    settings = RecoverySettings()
    database_settings = DatabaseSettings()
    fault_settings = FaultCaptureSettings()

    configure_logging(
        log_level=Settings().log_level,
        service_name="opspilot-recovery",
    )

    stop_event = Event()

    def request_shutdown(signum, frame):
        stop_event.set()

    previous_sigint = signal.signal(
        signal.SIGINT,
        request_shutdown,
    )

    try:
        previous_sigterm = signal.signal(
            signal.SIGTERM,
            request_shutdown,
        )

        try:
            run_recovery(
                settings=settings,
                database_settings=database_settings,
                fault_settings=fault_settings,
                stop_event=stop_event,
            )

        finally:
            signal.signal(
                signal.SIGTERM,
                previous_sigterm,
            )

    finally:
        signal.signal(
            signal.SIGINT,
            previous_sigint,
        )


if __name__ == "__main__":
    main()
