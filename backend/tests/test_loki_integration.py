import json
import os
import secrets
import subprocess
from datetime import datetime
from time import monotonic, sleep, time_ns
from uuid import UUID, uuid4

import httpx
import pytest

from app.core.config import PROJECT_ROOT

pytestmark = pytest.mark.skipif(
    os.getenv("OPSPILOT_RUN_LOKI_INTEGRATION") != "1",
    reason="Loki integration tests require Docker",
)

LOG_SELECTOR = '{service="demo-api",environment="sandbox"}'

ORDER_QUERY = LOG_SELECTOR + ' | json | path="/orders/{order_id}"' + ' | __error__=""'


def test_application_logs_are_collectable_in_loki():
    project = f"opspilot-loki-integration-{uuid4().hex[:12]}"
    token = secrets.token_hex(32)

    environment = os.environ.copy()
    environment["OPSPILOT_DEMO_FAULT_TOKEN"] = token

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
                "compose.demo.yaml",
                "-f",
                "compose.loki.yaml",
                "-f",
                "compose.alloy.yaml",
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
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--interactive=false",
            "loki",
            "-config.file=/etc/loki/loki.yml",
            "-verify-config=true",
        )

        compose(
            "up",
            "-d",
            "--build",
            "--wait",
            "--wait-timeout",
            "90",
            "demo-api",
            "loki",
        )

        with httpx.Client(
            base_url="http://127.0.0.1:3100",
            timeout=10,
            trust_env=False,
        ) as loki_client:
            deadline = monotonic() + 90

            while monotonic() < deadline:
                try:
                    response = loki_client.get("/ready")

                    if response.status_code == 200:
                        break

                except httpx.RequestError:
                    pass

                sleep(1)

            else:
                pytest.fail("Loki did not become ready")

            print("PASS: Loki readiness")

            compose(
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "--interactive=false",
                "alloy",
                "validate",
                "/etc/alloy/config.alloy",
            )

            print("PASS: Alloy configuration validation")

            compose("up", "-d", "alloy")

            alloy_id = compose(
                "ps",
                "-q",
                "alloy",
                capture_output=True,
            ).stdout.strip()

            assert alloy_id

            container = subprocess.run(
                ["docker", "inspect", alloy_id],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
                text=True,
                timeout=30,
            )

            inspection = json.loads(container.stdout)[0]

            assert inspection["Config"]["User"] == "10001:10001"
            assert inspection["HostConfig"]["ReadonlyRootfs"]

            log_mount = next(
                mount
                for mount in inspection["Mounts"]
                if mount["Destination"] == "/var/log/opspilot"
            )

            assert log_mount["RW"] is False

            assert not any(
                "docker.sock" in mount["Destination"] for mount in inspection["Mounts"]
            )

            assert not any(
                variable.startswith("OPSPILOT_DEMO_FAULT_TOKEN=")
                for variable in inspection["Config"]["Env"]
            )

            print("PASS: Alloy runtime security restrictions")

            start_ns = time_ns() - 1_000_000_000

            expected_records = {}

            with httpx.Client(
                base_url="http://127.0.0.1:8002",
                timeout=10,
                trust_env=False,
            ) as demo_client:
                scenarios = [
                    ("normal", [200, 200]),
                    ("error_rate", [200, 500]),
                    ("high_latency", [200]),
                    ("dependency_failure", [503, 503]),
                    ("normal", [200, 200]),
                ]

                for mode, expected_statuses in scenarios:
                    response = demo_client.post(
                        "/internal/faults",
                        json={"mode": mode},
                        headers={
                            "X-Demo-Fault-Token": token,
                        },
                    )

                    assert response.status_code == 200

                    for expected_status in expected_statuses:
                        response = demo_client.get("/orders/1001")

                        assert response.status_code == expected_status

                        request_id = response.headers["X-Request-ID"]

                        UUID(request_id)

                        assert request_id not in expected_records

                        expected_records[request_id] = (
                            expected_status,
                            mode,
                        )

                    print(f"PASS: Generated {mode} requests")

            assert len(expected_records) == 9

            def query(expression):
                response = loki_client.get(
                    "/loki/api/v1/query_range",
                    params={
                        "query": expression,
                        "start": str(start_ns),
                        "end": str(time_ns()),
                        "limit": 100,
                        "direction": "forward",
                    },
                )

                response.raise_for_status()

                payload = response.json()

                assert payload["status"] == "success"
                assert payload["data"]["resultType"] == "streams"

                records = []

                for stream in payload["data"]["result"]:
                    for timestamp, line in stream["values"]:
                        assert token not in line

                        records.append((int(timestamp), json.loads(line)))

                return records

            deadline = monotonic() + 90

            while monotonic() < deadline:
                records = query(ORDER_QUERY)

                if len(records) >= len(expected_records):
                    break

                sleep(1)

            else:
                pytest.fail("Application logs did not reach Loki")

            assert len(records) == len(expected_records)

            actual_request_ids = {record["request_id"] for _, record in records}

            assert actual_request_ids == set(expected_records)

            for timestamp_ns, record in records:
                expected_status, mode = expected_records[record["request_id"]]

                assert record["service"] == "demo-api"
                assert record["path"] == "/orders/{order_id}"
                assert record["method"] == "GET"
                assert record["status_code"] == expected_status

                assert record["event"] == "http_request_completed"

                assert record["duration_ms"] >= 0

                expected_level = "ERROR" if expected_status >= 500 else "INFO"

                assert record["level"] == expected_level

                if mode == "high_latency":
                    assert record["duration_ms"] >= 900

                application_timestamp_ns = (
                    round(
                        datetime.fromisoformat(record["timestamp"]).timestamp()
                        * 1_000_000
                    )
                    * 1000
                )

                assert abs(timestamp_ns - application_timestamp_ns) <= 1000

            print("PASS: All nine application logs retrieved")
            print("PASS: Original application timestamps preserved")
            print("PASS: Request IDs correlated with HTTP responses")

            errors = query(ORDER_QUERY + ' | level="ERROR"')

            assert len(errors) == 3

            assert sorted(record["status_code"] for _, record in errors) == [
                500,
                503,
                503,
            ]

            print("PASS: LogQL error classification")

            dependencies = query(ORDER_QUERY + " | status_code=503")

            assert len(dependencies) == 2

            print("PASS: LogQL dependency failure retrieval")

            latency = query(ORDER_QUERY + " | duration_ms>=900")

            assert len(latency) == 1
            assert latency[0][1]["status_code"] == 200

            print("PASS: LogQL high-latency retrieval")

            assert query(LOG_SELECTOR)

            print("PASS: Fault token excluded from retrieved logs")

            print("Retrieved operational evidence:")

            for _, record in records:
                print(json.dumps(record))

            print("All application-to-Loki checks passed.")

    except Exception:
        compose(
            "logs",
            "--tail=100",
            "demo-api",
            "loki",
            "alloy",
            check=False,
        )

        raise

    finally:
        compose(
            "down",
            "--volumes",
            "--remove-orphans",
        )
