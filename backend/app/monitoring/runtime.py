import signal
from threading import Event

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT, Settings
from app.core.database import (
    create_database_engine,
    create_session_factory,
)
from app.core.database_config import DatabaseSettings
from app.core.logging import configure_logging
from app.core.service_endpoints import ServiceEndpoints
from app.incidents.detector import IncidentDetector
from app.monitoring.cycle import MonitoringCycle
from app.monitoring.runner import MonitoringRunner
from app.observability.loki import LokiClient
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient


class MonitoringSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPSPILOT_MONITOR_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    interval_seconds: float = Field(
        default=15.0,
        ge=1.0,
        le=300.0,
        allow_inf_nan=False,
    )

    http_timeout_seconds: float = Field(
        default=5.0,
        ge=1.0,
        le=10.0,
        allow_inf_nan=False,
    )


def run_monitoring(
    *,
    settings: MonitoringSettings,
    database_settings: DatabaseSettings,
    stop_event: Event,
) -> None:
    if not database_settings.app_password.get_secret_value().strip():
        raise ValueError("Database application password must not be blank")

    endpoints = ServiceEndpoints()
    engine = create_database_engine(database_settings)

    try:
        session_factory = create_session_factory(engine)

        with (
            httpx.Client(
                base_url=endpoints.prometheus_url,
                timeout=settings.http_timeout_seconds,
                trust_env=False,
            ) as prometheus_http,
            httpx.Client(
                base_url=endpoints.loki_url,
                timeout=settings.http_timeout_seconds,
                trust_env=False,
            ) as loki_http,
        ):
            cycle = MonitoringCycle(
                metrics_collector=MetricsCollector(PrometheusClient(prometheus_http)),
                incident_detector=IncidentDetector(),
                loki_client=LokiClient(loki_http),
                session_factory=session_factory,
                interval_seconds=settings.interval_seconds,
            )

            runner = MonitoringRunner(
                cycle=cycle,
                interval_seconds=settings.interval_seconds,
            )

            runner.run_forever(stop_event)

    finally:
        engine.dispose()


def main() -> None:
    settings = MonitoringSettings()
    database_settings = DatabaseSettings()

    configure_logging(
        log_level=Settings().log_level,
        service_name="opspilot-monitor",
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
            run_monitoring(
                settings=settings,
                database_settings=database_settings,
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
