import json
import os
import secrets
import subprocess
from time import monotonic, sleep, time_ns
from uuid import uuid4

import httpx
import pytest

from app.core.config import PROJECT_ROOT

pytestmark = pytest.mark.skipif(
    os.getenv("OPSPILOT_RUN_GRAFANA_INTEGRATION") != "1",
    reason="Grafana integration tests require Docker",
)


def test_grafana_operational_dashboard():
    project = f"opspilot-grafana-integration-{uuid4().hex[:12]}"

    password = secrets.token_hex(32)
    fault_token = secrets.token_hex(32)

    environment = os.environ.copy()
    environment["OPSPILOT_GRAFANA_ADMIN_PASSWORD"] = password
    environment["OPSPILOT_DEMO_FAULT_TOKEN"] = fault_token
    environment["OPSPILOT_POSTGRES_PASSWORD"] = secrets.token_hex(32)
    environment["OPSPILOT_POSTGRES_APP_PASSWORD"] = secrets.token_hex(32)
    environment["OPSPILOT_POSTGRES_MIGRATOR_PASSWORD"] = secrets.token_hex(32)
    environment["OPSPILOT_REDIS_PASSWORD"] = secrets.token_hex(32)

    def compose(*arguments, check=True, capture_output=False):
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
                "compose.redis.yaml",
                "-f",
                "compose.migrations.yaml",
                "-f",
                "compose.demo.yaml",
                "-f",
                "compose.prometheus.yaml",
                "-f",
                "compose.loki.yaml",
                "-f",
                "compose.alloy.yaml",
                "-f",
                "compose.grafana.yaml",
                *arguments,
            ],
            cwd=PROJECT_ROOT,
            env=environment,
            stdin=subprocess.DEVNULL,
            check=check,
            capture_output=capture_output,
            text=True,
            timeout=300,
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
            "redis",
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

        revision = compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--interactive=false",
            "migrate",
            "current",
            capture_output=True,
        )

        assert "0004_create_remediation_attempts (head)" in revision.stdout

        print("PASS: Database migrations applied")

        compose(
            "up",
            "-d",
            "--build",
            "--wait",
            "--wait-timeout",
            "90",
            "api",
            "demo-api",
            "prometheus",
            "loki",
            "alloy",
            "grafana",
        )

        def get_networks(service):
            container_id = compose(
                "ps",
                "-q",
                service,
                capture_output=True,
            ).stdout.strip()

            assert container_id

            result = subprocess.run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{json .NetworkSettings.Networks}}",
                    container_id,
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
                text=True,
                timeout=30,
            )

            return set(json.loads(result.stdout))

        control_networks = get_networks("api")
        sandbox_networks = get_networks("demo-api")

        assert len(control_networks) == 1
        assert len(sandbox_networks) == 1

        assert control_networks.isdisjoint(sandbox_networks)

        for service in ("postgres", "redis"):
            assert get_networks(service) == control_networks

        for service in ("prometheus", "loki", "alloy", "grafana"):
            assert get_networks(service) == sandbox_networks

        print("PASS: Control plane and sandbox network isolation")

        def verify_control_plane():
            with httpx.Client(
                base_url="http://127.0.0.1:8001",
                timeout=10,
                trust_env=False,
            ) as client:
                health = client.get("/health")

                assert health.status_code == 200

                assert health.json() == {
                    "service": "opspilot-api",
                    "status": "healthy",
                }

                readiness = client.get("/ready")

                assert readiness.status_code == 200

                assert readiness.json() == {
                    "service": "opspilot-api",
                    "status": "ready",
                    "database": "available",
                    "redis": "available",
                }

        verify_control_plane()

        print("PASS: Control plane health and dependency readiness")

        with (
            httpx.Client(
                base_url="http://127.0.0.1:3000",
                auth=("admin", password),
                timeout=10,
                trust_env=False,
            ) as grafana,
            httpx.Client(
                base_url="http://127.0.0.1:8002",
                timeout=10,
                trust_env=False,
            ) as demo,
        ):
            deadline = monotonic() + 90

            while monotonic() < deadline:
                try:
                    response = grafana.get("/api/health")

                    if (
                        response.status_code == 200
                        and response.json().get("database") == "ok"
                    ):
                        break

                except httpx.RequestError:
                    pass

                sleep(1)

            else:
                pytest.fail("Grafana did not become ready")

            print("PASS: Grafana readiness")

            response = grafana.get(
                "/api/datasources",
                auth=None,
            )

            assert response.status_code == 401

            print("PASS: Anonymous data source access rejected")

            expected_sources = {
                "opspilot-prometheus": (
                    "prometheus",
                    "http://prometheus:9090",
                ),
                "opspilot-loki": (
                    "loki",
                    "http://loki:3100",
                ),
            }

            for uid, (source_type, url) in expected_sources.items():
                response = grafana.get(f"/api/datasources/uid/{uid}")

                response.raise_for_status()

                source = response.json()

                assert source["type"] == source_type
                assert source["url"] == url
                assert source["readOnly"] is True

                print(f"PASS: Provisioned {source_type} data source")

            response = grafana.get("/api/dashboards/uid/opspilot-operational-overview")

            response.raise_for_status()

            payload = response.json()

            assert payload["meta"]["provisioned"] is True

            dashboard = payload["dashboard"]

            assert dashboard["title"] == ("OpsPilotAI - Operational Overview")

            assert dashboard["editable"] is False

            panels = dashboard["panels"]

            assert {panel["title"] for panel in panels} == {
                "Demo API Availability",
                "Request Throughput",
                "HTTP 5xx Error Rate",
                "P95 Request Latency",
                "Application Logs",
            }

            print("PASS: All five dashboard panels provisioned")

            start_ns = time_ns() - 1_000_000_000

            response = demo.post(
                "/internal/faults",
                json={"mode": "dependency_failure"},
                headers={
                    "X-Demo-Fault-Token": fault_token,
                },
            )

            assert response.status_code == 200

            failure = demo.get("/orders/1001")

            assert failure.status_code == 503

            verify_control_plane()

            print("PASS: Control plane remains ready during sandbox failure")

            request_id = failure.headers["X-Request-ID"]

            deadline = monotonic() + 60

            while monotonic() < deadline:
                response = grafana.get(
                    "/api/datasources/proxy/uid/opspilot-prometheus/api/v1/query",
                    params={
                        "query": (
                            "sum(opspilot_demo_http_requests_total"
                            '{job="demo-api",status="503"})'
                        ),
                    },
                )

                response.raise_for_status()

                payload = response.json()

                assert payload["status"] == "success"

                results = payload["data"]["result"]

                if results:
                    assert float(results[0]["value"][1]) == 1
                    break

                sleep(1)

            else:
                pytest.fail("Prometheus evidence unavailable")

            print("PASS: Prometheus evidence through Grafana")

            deadline = monotonic() + 90

            expression = (
                '{service="demo-api",environment="sandbox"}'
                " | json | status_code=503"
                f' | request_id="{request_id}"'
            )

            while monotonic() < deadline:
                response = grafana.get(
                    "/api/datasources/proxy/uid/opspilot-loki/loki/api/v1/query_range",
                    params={
                        "query": expression,
                        "start": str(start_ns),
                        "end": str(time_ns()),
                        "limit": 100,
                    },
                )

                response.raise_for_status()

                payload = response.json()

                assert payload["status"] == "success"

                streams = payload["data"]["result"]

                if streams:
                    entries = [
                        line for stream in streams for _, line in stream["values"]
                    ]

                    assert len(entries) == 1
                    assert request_id in entries[0]
                    assert fault_token not in entries[0]

                    break

                sleep(1)

            else:
                pytest.fail("Loki evidence unavailable")

            print("PASS: Loki evidence through Grafana")

            response = demo.post(
                "/internal/faults",
                json={"mode": "normal"},
                headers={
                    "X-Demo-Fault-Token": fault_token,
                },
            )

            assert response.status_code == 200
            assert demo.get("/orders/1001").status_code == 200

            print("PASS: Demo application recovery")

            verify_control_plane()

            print("PASS: Complete infrastructure remains operational")

            print("All Grafana integration checks passed.")

    except Exception:
        compose(
            "logs",
            "--tail=80",
            "grafana",
            "prometheus",
            "loki",
            "alloy",
            "demo-api",
            "api",
            "postgres",
            "redis",
            check=False,
        )

        raise

    finally:
        compose(
            "down",
            "--volumes",
            "--remove-orphans",
        )
