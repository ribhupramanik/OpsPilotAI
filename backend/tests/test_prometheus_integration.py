import math
import os
import secrets
import subprocess
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.agents.tools import InvestigationTools
from app.core.config import PROJECT_ROOT
from app.core.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
)
from app.core.database_config import DatabaseSettings
from app.models import (
    Incident,
    Investigation,
    RemediationApproval,
    RemediationAttempt,
    RemediationExecution,
    RemediationRecoveryAttempt,
    RemediationResetIntent,
)
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.execution_schemas import ExecutionRequest
from app.remediation.execution_service import ExecutionService
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
)
from app.remediation.integrity import compute_review_fingerprint
from app.remediation.recovery_context import reconstruct_recovery_context
from app.remediation.recovery_evidence import RecoveryEvidence

pytestmark = pytest.mark.skipif(
    os.getenv("OPSPILOT_RUN_PROMETHEUS_INTEGRATION") != "1",
    reason="Prometheus integration tests require Docker",
)

REQUEST_METRIC = "opspilot_demo_http_requests_total"
DURATION_METRIC = "opspilot_demo_http_request_duration_seconds"

THROUGHPUT = f'sum(rate({REQUEST_METRIC}{{job="demo-api"}}[20s]))'

ERROR_RATE = (
    f"100 * sum(rate({REQUEST_METRIC}"
    '{job="demo-api",status=~"5.."}[20s]))'
    f" / {THROUGHPUT}"
)

DEPENDENCY_ERROR_RATE = (
    f"100 * sum(rate({REQUEST_METRIC}"
    '{job="demo-api",status="503"}[20s]))'
    f" / {THROUGHPUT}"
)

P95_LATENCY = (
    "histogram_quantile(0.95, sum by (le) ("
    f'rate({DURATION_METRIC}_bucket{{job="demo-api"}}[20s])'
    "))"
)

TOTAL_REQUESTS = f'sum({REQUEST_METRIC}{{job="demo-api"}})'


def seed_live_recovery(
    *,
    factory,
    fault,
    error_rate,
):
    observed_at = datetime.now(UTC)

    incident_id = uuid4()

    investigation_id = uuid4()

    attempt_id = uuid4()

    operator_id = "live-integration-operator"

    actions = (
        "check_service_health",
        "inspect_service_metrics",
        "reset_demo_fault",
    )

    with session_scope(factory) as session:
        incident = Incident(
            id=incident_id,
            title="Live dependency failure incident",
            description="Observed dependency failure in the demo service",
            service_name="demo-api",
            severity="critical",
            status="open",
            incident_kind="elevated_error_rate",
            first_observed_at=observed_at,
            last_observed_at=observed_at,
            created_at=observed_at,
        )

        session.add(incident)

        session.flush()

        investigation = Investigation(
            id=investigation_id,
            incident_id=incident_id,
            model_name="openai/gpt-oss-20b",
            status="completed",
            incident_context={
                "incident_id": str(incident_id),
                "service_name": "demo-api",
                "incident_kind": "elevated_error_rate",
                "severity": "critical",
                "title": incident.title,
                "first_observed_at": observed_at.isoformat(),
                "last_observed_at": observed_at.isoformat(),
                "fault_state": fault.model_dump(mode="json"),
            },
            report={
                "status": "completed",
                "summary": "Dependency failure observed",
                "hypotheses": [
                    {
                        "statement": (
                            "The active dependency fault is causing "
                            "elevated request failures"
                        ),
                        "confidence": "high",
                        "evidence_ids": ["E1"],
                    },
                ],
                "recommended_actions": [
                    "Inspect operational metrics",
                ],
                "limitations": [
                    "Recovery requires independent verification",
                ],
            },
            evidence=[
                {
                    "evidence_id": "E1",
                    "source": "prometheus",
                    "observed_at": observed_at.isoformat(),
                    "summary": (f"error_rate_percent={error_rate:.3f}"),
                },
            ],
            tool_calls_used=1,
            created_at=observed_at,
        )

        session.add(investigation)

        session.flush()

        attempt = RemediationAttempt(
            id=attempt_id,
            investigation_id=investigation_id,
            model_name="openai/gpt-oss-20b",
            status="planned",
            plan={
                "summary": "Recover the sandbox dependency fault",
                "actions": [
                    {
                        "action": action,
                        "target_service": "demo-api",
                        "reason": "Inspect and recover the sandbox",
                        "evidence_ids": ["E1"],
                    }
                    for action in actions
                ],
                "limitations": [
                    "Recovery requires independent verification",
                ],
            },
            risk_level="medium",
            changes_state=True,
            requires_approval=True,
            created_at=observed_at,
        )

        session.add(attempt)

        session.flush()

        fingerprint = compute_review_fingerprint(
            attempt=attempt,
            investigation=investigation,
        )

        approval = RemediationApproval(
            id=uuid4(),
            remediation_attempt_id=attempt_id,
            reviewer_id=operator_id,
            decision="approved",
            reason="Approved sandbox recovery integration test",
            review_fingerprint=fingerprint,
            fingerprint_version=1,
            decided_at=observed_at,
        )

        session.add(approval)

        session.commit()

    return attempt_id, fingerprint, operator_id


def test_prometheus_incident_observability(monkeypatch):
    project = f"opspilot-prometheus-integration-{uuid4().hex[:12]}"
    token = secrets.token_hex(32)

    environment = os.environ.copy()
    environment["OPSPILOT_DEMO_FAULT_TOKEN"] = token

    environment["OPSPILOT_POSTGRES_PASSWORD"] = secrets.token_hex(24)

    environment["OPSPILOT_POSTGRES_MIGRATOR_PASSWORD"] = secrets.token_hex(24)

    environment["OPSPILOT_POSTGRES_APP_PASSWORD"] = secrets.token_hex(24)

    environment["OPSPILOT_OPERATOR_TOKEN"] = secrets.token_urlsafe(48)

    environment["OPSPILOT_OPERATOR_REVIEWER_ID"] = "integration-operator"

    environment["GROQ_API_KEY"] = "unused-integration-test-key"

    environment["OPSPILOT_RECOVERY_INTERVAL_SECONDS"] = "2"

    environment["OPSPILOT_RECOVERY_BATCH_SIZE"] = "10"

    environment["OPSPILOT_RECOVERY_HTTP_TIMEOUT_SECONDS"] = "5"

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_HOST",
        "127.0.0.1",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PORT",
        "5433",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_DATABASE",
        "opspilot",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        environment["OPSPILOT_POSTGRES_MIGRATOR_PASSWORD"],
    )

    app_engine = None

    def compose(*arguments, check=True):
        return subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                project,
                "-f",
                "compose.yaml",
                "-f",
                "compose.database.yaml",
                "-f",
                "compose.demo.yaml",
                "-f",
                "compose.prometheus.yaml",
                "-f",
                "compose.migrations.yaml",
                "-f",
                "compose.loki.yaml",
                "-f",
                "compose.runtime.yaml",
                *arguments,
            ],
            cwd=PROJECT_ROOT,
            env=environment,
            stdin=subprocess.DEVNULL,
            check=check,
            text=True,
            timeout=300,
        )

    try:
        compose("config", "--quiet")

        compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--interactive=false",
            "--entrypoint",
            "/bin/promtool",
            "prometheus",
            "check",
            "config",
            "/etc/prometheus/prometheus.yml",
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
            "postgres",
            "loki",
        )
        config = Config(
            str(PROJECT_ROOT / "backend" / "alembic.ini"),
        )

        command.upgrade(
            config,
            "head",
        )

        database_settings = DatabaseSettings(
            host="127.0.0.1",
            port=5433,
            database="opspilot",
            username="opspilot_app",
            app_password=(environment["OPSPILOT_POSTGRES_APP_PASSWORD"]),
            _env_file=None,
        )

        app_engine = create_database_engine(
            database_settings,
        )

        factory = create_session_factory(
            app_engine,
        )

        print("PASS: PostgreSQL recovery schema initialized")
        with httpx.Client(
            timeout=10,
            trust_env=False,
        ) as client:

            def query(expression, timestamp=None):
                parameters = {"query": expression}

                if timestamp is not None:
                    parameters["time"] = timestamp

                response = client.get(
                    "http://127.0.0.1:9090/api/v1/query",
                    params=parameters,
                )

                response.raise_for_status()

                payload = response.json()

                assert payload["status"] == "success"

                return payload["data"]["result"]

            def wait_for_value(expression, expected):
                deadline = monotonic() + 40

                while monotonic() < deadline:
                    results = query(expression)

                    if len(results) == 1:
                        value = float(results[0]["value"][1])

                        if value == expected:
                            return

                    sleep(1)

                raise AssertionError(f"Expected {expected} for {expression}")

            def measure(expression, timestamp):
                results = query(expression, timestamp)

                assert len(results) == 1, expression

                value = float(results[0]["value"][1])

                assert math.isfinite(value), expression

                return value

            def set_mode(mode):
                response = client.post(
                    "http://127.0.0.1:8002/internal/faults",
                    json={"mode": mode},
                    headers={
                        "X-Demo-Fault-Token": token,
                    },
                )

                assert response.status_code == 200
                assert response.json() == {"mode": mode}

            def request_order(order_id=1001):
                response = client.get(
                    f"http://127.0.0.1:8002/orders/{order_id}",
                )

                return response.status_code

            def observe_mode(
                mode,
                *,
                configure=True,
                duration=27,
            ):
                if configure:
                    set_mode(mode)

                deadline = monotonic() + duration
                request_count = 0

                while monotonic() < deadline:
                    order_id = 1001 + request_count % 2

                    request_order(order_id)

                    request_count += 1

                    sleep(0.2)

                timestamps = query("time()")
                timestamp = float(timestamps[1])

                result = {
                    "error_rate": measure(ERROR_RATE, timestamp),
                    "p95_latency": measure(P95_LATENCY, timestamp),
                    "throughput": measure(THROUGHPUT, timestamp),
                    "dependency_error_rate": measure(
                        DEPENDENCY_ERROR_RATE,
                        timestamp,
                    ),
                }

                assert result["throughput"] > 0

                print(
                    f"{mode}: "
                    f"error_rate={result['error_rate']:.2f}%, "
                    f"p95={result['p95_latency']:.4f}s, "
                    f"throughput={result['throughput']:.2f} req/s, "
                    f"dependency_error_rate="
                    f"{result['dependency_error_rate']:.2f}%"
                )

                return result, timestamp

            wait_for_value('up{job="demo-api"}', 1)
            wait_for_value('up{job="prometheus"}', 1)

            set_mode("error_rate")
            assert request_order() == 200
            assert request_order() == 500

            set_mode("dependency_failure")
            assert request_order() == 503

            set_mode("normal")
            assert request_order() == 200

            wait_for_value(TOTAL_REQUESTS, 4)

            baseline, _ = observe_mode("normal")

            assert baseline["error_rate"] == pytest.approx(0)
            assert baseline["p95_latency"] < 0.25

            print("PASS: Normal operational baseline")

            errors, _ = observe_mode("error_rate")

            assert 35 <= errors["error_rate"] <= 65

            print("PASS: Elevated error rate detected")

            latency, _ = observe_mode("high_latency")

            assert latency["error_rate"] == pytest.approx(0)
            assert latency["p95_latency"] >= 0.9

            print("PASS: Elevated latency detected")

            dependency, _ = observe_mode(
                "dependency_failure",
                duration=80,
            )

            assert dependency["error_rate"] >= 95
            assert dependency["dependency_error_rate"] >= 95

            print("PASS: Dependency failure detected")

            with (
                httpx.Client(
                    base_url="http://127.0.0.1:8002",
                    timeout=10,
                    trust_env=False,
                ) as demo_http,
                httpx.Client(
                    base_url="http://127.0.0.1:9090",
                    timeout=10,
                    trust_env=False,
                ) as prometheus_http,
            ):
                fault_client = FaultControlClient(
                    demo_http=demo_http,
                    fault_token=token,
                )

                prometheus_client = PrometheusClient(
                    prometheus_http,
                )

                metrics_collector = MetricsCollector(
                    prometheus_client,
                )

                investigation_tools = Mock(
                    spec=InvestigationTools,
                )

                dispatcher = ActionDispatcher(
                    demo_http=demo_http,
                    metrics_collector=metrics_collector,
                    investigation_tools=investigation_tools,
                    fault_client=fault_client,
                    prometheus_client=prometheus_client,
                )

                fault_before_reset = fault_client.get_state()

                assert fault_before_reset.mode == "dependency_failure"

                reset_evidence = dispatcher.collect_reset_evidence(
                    authorized_fault=fault_before_reset,
                    evaluation_time=datetime.now(UTC),
                )

                assert reset_evidence.fault == fault_before_reset

                assert reset_evidence.target_instance == "demo-api:8000"

                assert reset_evidence.minimum_sample_count >= 8

                assert reset_evidence.availability == 1.0

                assert reset_evidence.request_rate >= 0.2

                assert reset_evidence.error_rate_percent >= 95.0

                print("PASS: Live pre-reset evidence collected")

                (
                    attempt_id,
                    fingerprint,
                    operator_id,
                ) = seed_live_recovery(
                    factory=factory,
                    fault=fault_before_reset,
                    error_rate=reset_evidence.error_rate_percent,
                )

                reset_spy = Mock(
                    wraps=fault_client.reset_demo_fault,
                )

                monkeypatch.setattr(
                    fault_client,
                    "reset_demo_fault",
                    reset_spy,
                )

                execution_service = ExecutionService(
                    session_factory=factory,
                    dispatcher=dispatcher,
                    clock=lambda: datetime.now(UTC),
                )

                execution_id = execution_service.run(
                    attempt_id=attempt_id,
                    request=ExecutionRequest(
                        review_fingerprint=fingerprint,
                    ),
                    operator_id=operator_id,
                )

                reset_spy.assert_called_once_with(
                    expected_state=fault_before_reset,
                )

                with session_scope(factory) as observer:
                    execution = observer.get(
                        RemediationExecution,
                        execution_id,
                    )

                    intent = observer.get(
                        RemediationResetIntent,
                        execution_id,
                    )

                    assert execution is not None

                    assert intent is not None

                    assert execution.status == "pending_recovery", (
                        execution.status,
                        execution.error_code,
                        execution.action_results,
                    )

                    assert execution.finished_at is None

                    assert execution.verification_result is None

                    assert len(execution.action_results) == 3

                    assert all(
                        result["status"] == "succeeded"
                        for result in execution.action_results
                    )

                    context = reconstruct_recovery_context(
                        execution=execution,
                        intent=intent,
                    )

                    reset_result = execution.action_results[-1]

                    acknowledgement_received_at = context.acknowledgement_received_at

                    reset_evidence = context.reset_evidence

                assert app_engine.pool.checkedout() == 0

                print("PASS: Approved execution completed")
                print("PASS: Durable reset intent persisted")
                print("PASS: Reset acknowledgement persisted")

                assert reset_result["status"] == "succeeded"

                acknowledged_fault = FaultState.model_validate(
                    reset_result["details"]["after"],
                )

                assert acknowledged_fault.mode == "normal"

                assert acknowledged_fault.instance_id == fault_before_reset.instance_id

                assert (
                    acknowledged_fault.generation == fault_before_reset.generation + 1
                )

                recovery_started_at = max(
                    acknowledged_fault.changed_at,
                    acknowledgement_received_at,
                )

                print("PASS: Conditional reset acknowledged")

                verification_arguments = {
                    "reset_evidence": reset_evidence,
                    "acknowledged_fault": acknowledged_fault,
                    "acknowledgement_received_at": acknowledgement_received_at,
                    "clock": lambda: datetime.now(UTC),
                }

                with pytest.raises(ExecutionSafetyError) as captured:
                    dispatcher.verify_recovery(
                        **verification_arguments,
                    )

                assert captured.value.code == "recovery_window_incomplete"

                assert fault_client.get_state() == acknowledged_fault

                print("PASS: Premature recovery verification rejected")

                assert (
                    execution_service.complete_recovery(
                        execution_id=execution_id,
                    )
                    == "waiting_for_window"
                )

                with session_scope(factory) as observer:
                    attempts = observer.scalars(
                        select(RemediationRecoveryAttempt).where(
                            RemediationRecoveryAttempt.execution_id == execution_id
                        ),
                    ).all()

                    assert attempts == []

                    execution = observer.get(
                        RemediationExecution,
                        execution_id,
                    )

                    assert execution.status == "pending_recovery"

                    assert execution.verification_result is None

                reset_spy.assert_called_once()

                assert app_engine.pool.checkedout() == 0

                print("PASS: Premature recovery reservation rejected")

                recovery, historical_timestamp = observe_mode(
                    "normal",
                    configure=False,
                    duration=80,
                )

                assert recovery["error_rate"] == pytest.approx(0)

                assert recovery["p95_latency"] < 0.25

                recovery_evidence = dispatcher.verify_recovery(
                    **verification_arguments,
                )

                assert isinstance(
                    recovery_evidence,
                    RecoveryEvidence,
                )

                assert recovery_evidence.fault == acknowledged_fault

                assert recovery_evidence.health_endpoint_ok is True

                assert (
                    recovery_evidence.target_instance == reset_evidence.target_instance
                )

                assert recovery_evidence.minimum_sample_count >= 8

                assert recovery_evidence.availability == 1.0

                assert recovery_evidence.request_rate >= 0.2

                assert recovery_evidence.error_rate_percent == pytest.approx(0)

                assert recovery_evidence.p95_latency_seconds < 0.5

                assert (
                    recovery_evidence.evaluation_time - recovery_started_at
                    >= timedelta(seconds=75)
                )

                assert (
                    timedelta(0)
                    <= recovery_evidence.evaluation_time - recovery_evidence.scraped_at
                    <= timedelta(seconds=15)
                )

                assert fault_client.get_state() == acknowledged_fault

                investigation_tools.get_logs_at.assert_not_called()

                print(
                    "Verified recovery: "
                    f"health={recovery_evidence.health_endpoint_ok}, "
                    f"availability={recovery_evidence.availability}, "
                    f"request_rate={recovery_evidence.request_rate:.3f}, "
                    f"error_rate={recovery_evidence.error_rate_percent:.3f}%, "
                    f"p95={recovery_evidence.p95_latency_seconds:.4f}s, "
                    f"samples={recovery_evidence.minimum_sample_count}"
                )

                print("PASS: Independent health check verified")
                print("PASS: Independent recovery metrics collected")
                print("PASS: Recovery fault identity preserved")
                print("PASS: Dispatcher recovery verification succeeded")
                print("PASS: Operational recovery detected")

                restarted_service = ExecutionService(
                    session_factory=create_session_factory(
                        app_engine,
                    ),
                    dispatcher=dispatcher,
                    clock=lambda: datetime.now(UTC),
                )

                compose(
                    "up",
                    "-d",
                    "--no-deps",
                    "--wait",
                    "--wait-timeout",
                    "30",
                    "recovery",
                )

                deadline = monotonic() + 120

                while monotonic() < deadline:
                    assert request_order() == 200

                    with session_scope(factory) as observer:
                        execution = observer.get(
                            RemediationExecution,
                            execution_id,
                        )

                        assert execution is not None

                        status = execution.status

                    if status == "succeeded":
                        break

                    assert status == "pending_recovery", status

                    sleep(0.2)

                else:
                    pytest.fail(
                        "Recovery worker did not settle the execution",
                    )

                assert fault_client.get_state() == acknowledged_fault

                print(
                    "PASS: Containerized recovery worker "
                    "automatically settled the pending execution"
                )

                compose(
                    "stop",
                    "recovery",
                )

                with session_scope(factory) as observer:
                    execution = observer.get(
                        RemediationExecution,
                        execution_id,
                        with_for_update={"nowait": True},
                    )

                    intent = observer.get(
                        RemediationResetIntent,
                        execution_id,
                    )

                    attempts = observer.scalars(
                        select(RemediationRecoveryAttempt).where(
                            RemediationRecoveryAttempt.execution_id == execution_id
                        ),
                    ).all()

                    assert execution is not None

                    assert intent is not None

                    assert execution.status == "succeeded"

                    assert execution.error_code is None

                    assert execution.finished_at is not None

                    assert len(attempts) == 1

                    attempt = attempts[0]

                    assert attempt.attempt_number == 1

                    assert attempt.status == "succeeded"

                    assert attempt.error_code is None

                    assert attempt.finished_at == (execution.finished_at)

                    assert (
                        attempt.started_at
                        <= attempt.finished_at
                        < attempt.lease_expires_at
                    )

                    assert execution.verification_result["status"] == "verified"

                    persisted_evidence = execution.verification_result["evidence"]

                    assert (
                        FaultState.model_validate(
                            persisted_evidence["fault"],
                        )
                        == acknowledged_fault
                    )

                    assert persisted_evidence["health_endpoint_ok"] is True

                    assert persisted_evidence["availability"] == 1.0

                    assert persisted_evidence["request_rate"] >= 0.2

                    assert persisted_evidence["error_rate_percent"] == pytest.approx(0)

                    assert persisted_evidence["p95_latency_seconds"] < 0.5

                    assert persisted_evidence["minimum_sample_count"] >= 8

                    assert persisted_evidence["target_instance"] == (
                        reset_evidence.target_instance
                    )

                    original_execution = {
                        column.name: getattr(
                            execution,
                            column.name,
                        )
                        for column in execution.__table__.columns
                    }

                    original_attempt = {
                        column.name: getattr(
                            attempt,
                            column.name,
                        )
                        for column in attempt.__table__.columns
                    }

                assert app_engine.pool.checkedout() == 0

                reset_spy.assert_called_once()

                print("PASS: Live claim-based recovery succeeded")
                print("PASS: Recovery attempt persisted")
                print("PASS: Verified execution evidence persisted")
                print("PASS: Atomic recovery settlement verified")

                with pytest.raises(
                    ExecutionSafetyError,
                    match="execution_not_pending_recovery",
                ):
                    restarted_service.complete_recovery(
                        execution_id=execution_id,
                    )

                with session_scope(factory) as observer:
                    execution = observer.get(
                        RemediationExecution,
                        execution_id,
                    )

                    attempts = observer.scalars(
                        select(RemediationRecoveryAttempt).where(
                            RemediationRecoveryAttempt.execution_id == execution_id
                        ),
                    ).all()

                    assert len(attempts) == 1

                    assert {
                        column.name: getattr(
                            execution,
                            column.name,
                        )
                        for column in execution.__table__.columns
                    } == original_execution

                    assert {
                        column.name: getattr(
                            attempts[0],
                            column.name,
                        )
                        for column in attempts[0].__table__.columns
                    } == original_attempt

                reset_spy.assert_called_once()

                assert fault_client.get_state() == acknowledged_fault

                assert app_engine.pool.checkedout() == 0

                print("PASS: Duplicate recovery completion rejected")
                print("PASS: Reset replay prevented")
                print("PASS: Terminal recovery history preserved")
                print("PASS: Complete live recovery lifecycle verified")

                set_mode("normal")

                changed_fault = fault_client.get_state()

                assert changed_fault.mode == "normal"

                assert changed_fault.instance_id == acknowledged_fault.instance_id

                assert changed_fault.generation == acknowledged_fault.generation + 1

                with pytest.raises(ExecutionSafetyError) as captured:
                    dispatcher.verify_recovery(
                        **verification_arguments,
                    )

                assert captured.value.code == "recovery_fault_state_changed"

                assert fault_client.get_state() == changed_fault

                print("PASS: Superseded recovery context rejected")

            historical_count = measure(
                TOTAL_REQUESTS,
                historical_timestamp,
            )

            compose(
                "up",
                "-d",
                "--no-deps",
                "--force-recreate",
                "--wait",
                "--wait-timeout",
                "90",
                "prometheus",
            )

            assert (
                measure(
                    TOTAL_REQUESTS,
                    historical_timestamp,
                )
                == historical_count
            )

            print("PASS: Historical metrics persisted")

            wait_for_value('up{job="demo-api"}', 1)

            print("PASS: Metric collection resumed")

    except Exception:
        compose(
            "logs",
            "--tail=100",
            "prometheus",
            "demo-api",
            "recovery",
            check=False,
        )

        raise

    finally:
        if app_engine is not None:
            app_engine.dispose()
        compose(
            "down",
            "--volumes",
            "--remove-orphans",
        )
