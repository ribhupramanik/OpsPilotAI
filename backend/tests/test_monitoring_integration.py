import json
import os
import secrets
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.core.config import PROJECT_ROOT
from app.core.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
)
from app.core.database_config import DatabaseSettings
from app.incidents.detector import IncidentDetector
from app.models import Incident
from app.monitoring.cycle import LOG_QUERY
from app.observability.loki import LokiClient
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient

pytestmark = pytest.mark.skipif(
    os.environ.get("OPSPILOT_RUN_MONITORING_INTEGRATION") != "1",
    reason="Monitoring integration testing is not enabled",
)


@pytest.fixture
def monitoring_infrastructure():
    project = f"opspilot-monitoring-{uuid4().hex[:12]}"

    app_password = secrets.token_hex(24)
    fault_token = secrets.token_hex(24)

    environment = {
        **os.environ,
        "OPSPILOT_POSTGRES_PASSWORD": secrets.token_hex(24),
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD": secrets.token_hex(24),
        "OPSPILOT_POSTGRES_APP_PASSWORD": app_password,
        "OPSPILOT_DEMO_FAULT_TOKEN": fault_token,
    }

    compose_files = (
        "compose.yaml",
        "compose.database.yaml",
        "compose.migrations.yaml",
        "compose.demo.yaml",
        "compose.prometheus.yaml",
        "compose.loki.yaml",
        "compose.alloy.yaml",
    )

    def compose(*arguments):
        command = [
            "docker",
            "compose",
            "--project-name",
            project,
        ]

        for filename in compose_files:
            command.extend(["-f", filename])

        subprocess.run(
            [*command, *arguments],
            cwd=PROJECT_ROOT,
            env=environment,
            stdin=subprocess.DEVNULL,
            check=True,
            timeout=300,
        )

    database_settings = DatabaseSettings(
        host="127.0.0.1",
        port=5433,
        database="opspilot",
        username="opspilot_app",
        app_password=app_password,
        _env_file=None,
    )

    try:
        compose("config", "--quiet")

        compose(
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "90",
            "postgres",
        )

        compose(
            "run",
            "--rm",
            "--build",
            "--no-deps",
            "-T",
            "--interactive=false",
            "migrate",
        )

        compose(
            "up",
            "-d",
            "--build",
            "--wait",
            "--wait-timeout",
            "90",
            "demo-api",
            "prometheus",
            "loki",
            "alloy",
        )

        yield database_settings, fault_token

    finally:
        compose(
            "down",
            "--volumes",
            "--remove-orphans",
        )


def read_monitoring_cycles(output_path):
    records = []

    for line in output_path.read_text(
        encoding="utf-8",
    ).splitlines():
        try:
            record = json.loads(line)

        except json.JSONDecodeError:
            continue

        if (
            isinstance(record, dict)
            and record.get("event") == "monitoring_cycle_completed"
        ):
            records.append(record["message"])

    return records


def drive_traffic_until(
    client,
    *,
    expected_status,
    condition,
    timeout,
    request_ids=None,
):
    deadline = time.monotonic() + timeout
    next_check = 0.0

    while time.monotonic() < deadline:
        response = client.get("/orders/1001")

        assert response.status_code == expected_status

        if request_ids is not None:
            request_ids.add(response.headers["X-Request-ID"])

        now = time.monotonic()

        if now >= next_check:
            result = condition()

            if result:
                return result

            next_check = now + 2.0

        time.sleep(0.2)

    pytest.fail(f"Monitoring condition was not reached within {timeout} seconds")


def test_autonomous_monitoring_lifecycle(
    monitoring_infrastructure,
    tmp_path,
):
    database_settings, fault_token = monitoring_infrastructure

    output_path = tmp_path / "monitoring.jsonl"

    engine = create_database_engine(database_settings)

    factory = create_session_factory(engine)

    def load_incidents():
        with session_scope(factory) as session:
            return session.execute(
                select(
                    Incident.id,
                    Incident.incident_kind,
                    Incident.severity,
                    Incident.status,
                    Incident.first_observed_at,
                    Incident.last_observed_at,
                ).where(Incident.service_name == "demo-api")
            ).all()

    def load_error_incident():
        incidents = [
            incident
            for incident in load_incidents()
            if incident.incident_kind == "elevated_error_rate"
        ]

        assert len(incidents) <= 1

        return incidents[0] if incidents else None

    try:
        with (
            httpx.Client(
                base_url="http://127.0.0.1:8002",
                timeout=5.0,
                trust_env=False,
            ) as demo,
            httpx.Client(
                base_url="http://127.0.0.1:9090",
                timeout=5.0,
                trust_env=False,
            ) as prometheus_http,
            httpx.Client(
                base_url="http://127.0.0.1:3100",
                timeout=5.0,
                trust_env=False,
            ) as loki_http,
        ):
            collector = MetricsCollector(PrometheusClient(prometheus_http))

            detector = IncidentDetector()

            def set_fault(mode):
                response = demo.post(
                    "/internal/faults",
                    json={"mode": mode},
                    headers={
                        "X-Demo-Fault-Token": fault_token,
                    },
                )

                assert response.status_code == 200

            def baseline_is_healthy():
                snapshot = collector.collect(
                    evaluation_time=time.time(),
                )

                return detector.detect(snapshot).status == "healthy"

            set_fault("normal")

            drive_traffic_until(
                demo,
                expected_status=200,
                condition=baseline_is_healthy,
                timeout=90,
            )

            assert load_incidents() == []

            print("PASS: Healthy operational baseline established")

            environment = {
                **os.environ,
                "OPSPILOT_POSTGRES_HOST": (database_settings.host),
                "OPSPILOT_POSTGRES_PORT": str(database_settings.port),
                "OPSPILOT_POSTGRES_DATABASE": (database_settings.database),
                "OPSPILOT_POSTGRES_USERNAME": (database_settings.username),
                "OPSPILOT_POSTGRES_APP_PASSWORD": (
                    database_settings.app_password.get_secret_value()
                ),
                "OPSPILOT_MONITOR_INTERVAL_SECONDS": "5",
                "OPSPILOT_MONITOR_HTTP_TIMEOUT_SECONDS": "5",
                "OPSPILOT_LOG_LEVEL": "INFO",
            }

            for variable in (
                "OPSPILOT_POSTGRES_PASSWORD",
                "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
                "OPSPILOT_DEMO_FAULT_TOKEN",
            ):
                environment.pop(variable, None)

            with output_path.open(
                "w",
                encoding="utf-8",
            ) as output:
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "app.monitoring",
                    ],
                    cwd=PROJECT_ROOT / "backend",
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                )

                def completed_cycles():
                    assert process.poll() is None

                    return read_monitoring_cycles(output_path)

                def monitor_reports_healthy():
                    return any(
                        "status=healthy incidents=0" in message
                        for message in completed_cycles()
                    )

                try:
                    drive_traffic_until(
                        demo,
                        expected_status=200,
                        condition=monitor_reports_healthy,
                        timeout=45,
                    )

                    assert load_incidents() == []

                    print("PASS: Independent monitor reports healthy")

                    set_fault("dependency_failure")

                    failed_request_ids = set()

                    def critical_incident_detected():
                        messages = completed_cycles()

                        has_log_evidence = any(
                            "status=incident" in message
                            and (
                                "log_evidence_status=available" in message
                                or "log_evidence_status=possibly_truncated" in message
                            )
                            for message in messages
                        )

                        incident = load_error_incident()

                        if (
                            incident is not None
                            and incident.severity == "critical"
                            and has_log_evidence
                        ):
                            return incident

                        return None

                    first_incident = drive_traffic_until(
                        demo,
                        expected_status=503,
                        condition=critical_incident_detected,
                        timeout=90,
                        request_ids=failed_request_ids,
                    )

                    assert first_incident.status == "open"

                    assert (
                        first_incident.first_observed_at
                        <= first_incident.last_observed_at
                    )

                    print(
                        "PASS: Critical incident detected "
                        "and persisted with log evidence"
                    )

                    def repeated_detection():
                        completed_cycles()

                        incident = load_error_incident()

                        assert incident is not None

                        assert incident.id == first_incident.id

                        if incident.last_observed_at > first_incident.last_observed_at:
                            return incident

                        return None

                    repeated_incident = drive_traffic_until(
                        demo,
                        expected_status=503,
                        condition=repeated_detection,
                        timeout=45,
                        request_ids=failed_request_ids,
                    )

                    assert (
                        repeated_incident.first_observed_at
                        == first_incident.first_observed_at
                    )

                    assert repeated_incident.severity == "critical"

                    print(
                        "PASS: Repeated detection deduplicated "
                        "with advancing observation timestamp"
                    )

                    loki = LokiClient(loki_http)

                    def correlated_failure_log_exists():
                        completed_cycles()

                        end_ns = time.time_ns()

                        logs = loki.query_range(
                            LOG_QUERY,
                            start_ns=end_ns - 60_000_000_000,
                            end_ns=end_ns,
                            limit=100,
                            direction="backward",
                        )

                        for log in logs:
                            payload = json.loads(log.line)

                            if (
                                payload.get("status_code") == 503
                                and payload.get("request_id") in failed_request_ids
                            ):
                                return True

                        return False

                    drive_traffic_until(
                        demo,
                        expected_status=503,
                        condition=correlated_failure_log_exists,
                        timeout=30,
                        request_ids=failed_request_ids,
                    )

                    print("PASS: Real HTTP 503 request correlated with Loki evidence")

                    recovery_start = len(completed_cycles())

                    set_fault("normal")

                    def monitor_detects_recovery():
                        messages = completed_cycles()[recovery_start:]

                        return any(
                            "status=healthy incidents=0" in message
                            for message in messages
                        )

                    drive_traffic_until(
                        demo,
                        expected_status=200,
                        condition=monitor_detects_recovery,
                        timeout=120,
                    )

                    recovered_incident = load_error_incident()

                    assert recovered_incident is not None

                    assert recovered_incident.id == first_incident.id

                    assert recovered_incident.status == "open"

                    assert recovered_incident.severity == "critical"

                    print(
                        "PASS: Operational recovery detected "
                        "and historical incident preserved"
                    )

                finally:
                    if process.poll() is None:
                        process.terminate()

                        try:
                            process.wait(timeout=60)

                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=10)

                assert process.returncode == 0

                print("PASS: Monitor gracefully stopped using SIGTERM")

    finally:
        engine.dispose()
