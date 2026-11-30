import json
import os
import secrets
import subprocess
from uuid import uuid4

import httpx
import pytest

from app.core.config import PROJECT_ROOT

pytestmark = pytest.mark.skipif(
    os.getenv("OPSPILOT_RUN_DEMO_INTEGRATION") != "1",
    reason="Demo integration tests require Docker",
)


def test_containerized_workload_and_fault_recovery():
    project = f"opspilot-demo-integration-{uuid4().hex[:12]}"
    token = secrets.token_hex(32)

    environment = os.environ.copy()
    environment["OPSPILOT_DEMO_FAULT_TOKEN"] = token

    def compose(*arguments, capture_output=False):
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
                "--profile",
                "workload",
                *arguments,
            ],
            cwd=PROJECT_ROOT,
            env=environment,
            check=True,
            text=True,
            capture_output=capture_output,
            timeout=300,
        )

    def run_container_workload(request_count):
        result = compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "demo-workload",
            "python",
            "-m",
            "app.demo",
            "--requests",
            str(request_count),
            "--interval",
            "0.1",
            capture_output=True,
        )

        return json.loads(result.stdout)

    try:
        compose("config", "--quiet")

        compose(
            "up",
            "-d",
            "--build",
            "--wait",
            "demo-api",
        )

        with httpx.Client(
            base_url="http://127.0.0.1:8002",
            timeout=10,
            trust_env=False,
        ) as client:

            def set_mode(mode):
                response = client.post(
                    "/internal/faults",
                    json={"mode": mode},
                    headers={
                        "X-Demo-Fault-Token": token,
                    },
                )

                assert response.status_code == 200
                assert response.json() == {"mode": mode}

            assert run_container_workload(4) == {
                "requests": 4,
                "status_codes": {"200": 4},
                "transport_errors": 0,
            }

            print("PASS: Normal workload")

            set_mode("error_rate")

            assert run_container_workload(4) == {
                "requests": 4,
                "status_codes": {
                    "200": 2,
                    "500": 2,
                },
                "transport_errors": 0,
            }

            print("PASS: Workload observes elevated error rate")

            set_mode("high_latency")

            assert run_container_workload(2) == {
                "requests": 2,
                "status_codes": {"200": 2},
                "transport_errors": 0,
            }

            print("PASS: Workload continues during high latency")

            set_mode("dependency_failure")

            assert run_container_workload(4) == {
                "requests": 4,
                "status_codes": {"503": 4},
                "transport_errors": 0,
            }

            print("PASS: Workload observes dependency failure")

            assert client.get("/health").status_code == 200

            set_mode("normal")

            assert run_container_workload(4) == {
                "requests": 4,
                "status_codes": {"200": 4},
                "transport_errors": 0,
            }

            print("PASS: Workload observes recovery")

        compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "demo-workload",
            "python",
            "-c",
            """
import os

assert os.getuid() != 0

for variable in (
    "OPSPILOT_DEMO_FAULT_TOKEN",
    "OPSPILOT_POSTGRES_PASSWORD",
    "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
    "OPSPILOT_POSTGRES_APP_PASSWORD",
    "OPSPILOT_REDIS_PASSWORD",
):
    assert variable not in os.environ

print("PASS: Workload credential isolation")
""",
        )

    finally:
        compose(
            "down",
            "--remove-orphans",
        )
