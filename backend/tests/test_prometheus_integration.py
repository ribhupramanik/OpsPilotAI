import math
import os
import secrets
import subprocess
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest

from app.core.config import PROJECT_ROOT
from app.observability.prometheus import PrometheusClient
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
)
from app.remediation.recovery_metrics import collect_recovery_metrics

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


def test_prometheus_incident_observability():
    project = f"opspilot-prometheus-integration-{uuid4().hex[:12]}"
    token = secrets.token_hex(32)

    environment = os.environ.copy()
    environment["OPSPILOT_DEMO_FAULT_TOKEN"] = token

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
                "compose.demo.yaml",
                "-f",
                "compose.prometheus.yaml",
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
        )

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

            dependency, _ = observe_mode("dependency_failure")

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

                fault_before_reset = fault_client.get_state()

                assert fault_before_reset.mode == "dependency_failure"

                reset_result = fault_client.reset_demo_fault(
                    expected_state=fault_before_reset,
                )

                acknowledgement_received_at = datetime.now(UTC)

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

                with pytest.raises(ExecutionSafetyError) as captured:
                    collect_recovery_metrics(
                        target_instance="demo-api:8000",
                        recovery_started_at=recovery_started_at,
                        evaluation_time=recovery_started_at,
                        prometheus_client=prometheus_client,
                    )

                assert captured.value.code == "recovery_window_incomplete"

                print("PASS: Premature recovery verification rejected")

                recovery, historical_timestamp = observe_mode(
                    "normal",
                    configure=False,
                    duration=80,
                )

                assert recovery["error_rate"] == pytest.approx(0)

                assert recovery["p95_latency"] < 0.25

                recovery_metrics = collect_recovery_metrics(
                    target_instance="demo-api:8000",
                    recovery_started_at=recovery_started_at,
                    evaluation_time=datetime.now(UTC),
                    prometheus_client=prometheus_client,
                )

                assert recovery_metrics.target_instance == "demo-api:8000"

                assert recovery_metrics.minimum_sample_count >= 8

                assert recovery_metrics.availability == 1.0

                assert recovery_metrics.request_rate >= 0.2

                assert recovery_metrics.error_rate_percent == pytest.approx(0)

                assert recovery_metrics.p95_latency_seconds < 0.5

                assert (
                    recovery_metrics.evaluation_time - recovery_started_at
                    >= timedelta(seconds=75)
                )

                assert (
                    timedelta(0)
                    <= recovery_metrics.evaluation_time - recovery_metrics.scraped_at
                    <= timedelta(seconds=15)
                )

                assert fault_client.get_state() == acknowledged_fault

                print(
                    "Recovery metrics: "
                    f"availability={recovery_metrics.availability}, "
                    f"request_rate={recovery_metrics.request_rate:.3f}, "
                    f"error_rate={recovery_metrics.error_rate_percent:.3f}%, "
                    f"p95={recovery_metrics.p95_latency_seconds:.4f}s, "
                    f"samples={recovery_metrics.minimum_sample_count}"
                )

                print("PASS: Independent recovery metrics collected")
                print("PASS: Recovery fault identity preserved")
                print("PASS: Operational recovery detected")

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
            check=False,
        )

        raise

    finally:
        compose(
            "down",
            "--volumes",
            "--remove-orphans",
        )
