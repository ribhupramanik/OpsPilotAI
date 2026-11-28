import http.client
import json
import math
import subprocess
from pathlib import Path
from uuid import UUID, uuid4

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_NAME = f"opspilot-smoke-{uuid4().hex[:12]}"
HOST = "127.0.0.1"
PORT = 8001

COMPOSE_COMMAND = (
    "docker",
    "compose",
    "-p",
    PROJECT_NAME,
    "-f",
    str(PROJECT_ROOT / "compose.yaml"),
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def run_command(*args: str, timeout: int = 60) -> str:
    result = subprocess.run(
        args,
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Command failed: {' '.join(args)}\n{result.stdout}\n{result.stderr}"
        )

    return result.stdout.strip()


def compose(*args: str, timeout: int = 60) -> str:
    return run_command(
        *COMPOSE_COMMAND,
        *args,
        timeout=timeout,
    )


def report(message: str) -> None:
    print(f"PASS: {message}", flush=True)


def verify_container() -> None:
    container_id = compose("ps", "-q", "api")

    require(bool(container_id), "API container not found")

    container = json.loads(run_command("docker", "inspect", container_id))[0]

    state = container["State"]
    config = container["Config"]
    host_config = container["HostConfig"]

    require(state["Running"], "Container is not running")
    require(
        state["Health"]["Status"] == "healthy",
        "Container is not healthy",
    )
    require(
        state["Health"]["FailingStreak"] == 0,
        "Container has failed health probes",
    )

    report("Container running and healthy")

    require(
        config["User"] == "opspilot",
        "Unexpected container runtime user",
    )
    require(
        "ALL" in host_config["CapDrop"],
        "Linux capabilities are not restricted",
    )
    require(
        "no-new-privileges:true" in host_config["SecurityOpt"],
        "Privilege escalation protection is missing",
    )
    require(
        host_config["RestartPolicy"]["Name"] == "no",
        "Unexpected restart policy",
    )

    uid = compose("exec", "-T", "api", "id", "-u")
    gid = compose("exec", "-T", "api", "id", "-g")

    require(uid == "10001", "Unexpected runtime UID")
    require(gid == "10001", "Unexpected runtime GID")

    report("Non-root execution and security configuration")

    log_config = host_config["LogConfig"]

    require(
        log_config["Type"] == "json-file",
        "Unexpected logging driver",
    )
    require(
        log_config["Config"].get("max-size") == "10m",
        "Incorrect maximum log size",
    )
    require(
        log_config["Config"].get("max-file") == "3",
        "Incorrect log rotation count",
    )

    report("Container log rotation")


def verify_configuration() -> None:
    compose(
        "exec",
        "-T",
        "api",
        "python",
        "-c",
        (
            "from app.core.config import get_settings; "
            "settings = get_settings(); "
            "assert settings.environment == 'production'; "
            "assert settings.debug is False; "
            "assert settings.log_level == 'INFO'"
        ),
    )

    report("Production application configuration")

    compose(
        "exec",
        "-T",
        "api",
        "python",
        "-m",
        "pip",
        "check",
    )

    report("Python dependency consistency")


def make_request(
    path: str,
    expected_status: int,
    expected_body: dict,
) -> str:
    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=5,
    )

    try:
        connection.request("GET", path)
        response = connection.getresponse()

        body = json.loads(response.read())
        request_id = response.getheader("X-Request-ID")

        require(
            response.status == expected_status,
            f"Expected HTTP {expected_status}, got {response.status}",
        )
        require(
            body == expected_body,
            "Unexpected HTTP response body",
        )
        require(
            bool(request_id),
            "Response is missing its request ID",
        )
        require(
            UUID(request_id).version == 4,
            "Request ID is not a valid UUID4",
        )

        return request_id

    finally:
        connection.close()


def verify_http_responses(secret: str) -> dict:
    health_body = {
        "status": "healthy",
        "service": "opspilot-api",
    }

    health_id = make_request(
        "/health",
        200,
        health_body,
    )

    missing_id = make_request(
        "/missing-route",
        404,
        {"detail": "Not Found"},
    )

    secret_id = make_request(
        f"/health?token={secret}",
        200,
        health_body,
    )

    require(
        len({health_id, missing_id, secret_id}) == 3,
        "Request IDs are not unique",
    )

    report("HTTP responses and unique request IDs")

    return {
        health_id: ("/health", 200, "INFO"),
        missing_id: ("unmatched", 404, "WARNING"),
        secret_id: ("/health", 200, "INFO"),
    }


def verify_logs(
    expected_requests: dict,
    secret: str,
) -> None:
    raw_logs = compose(
        "logs",
        "--no-color",
        "--no-log-prefix",
        "api",
    )

    require(
        secret not in raw_logs,
        "Sensitive query token exposed in logs",
    )

    records = [
        json.loads(line)
        for line in raw_logs.splitlines()
        if line.strip().startswith("{")
    ]

    require(bool(records), "No structured logs found")

    for request_id, expected in expected_requests.items():
        path, status_code, level = expected

        matching = [
            record
            for record in records
            if record.get("request_id") == request_id
            and record.get("logger") == "opspilot.http"
        ]

        require(
            len(matching) == 1,
            f"Expected one HTTP log for request {request_id}",
        )

        record = matching[0]

        require(
            record["event"] == "http_request_completed",
            "Unexpected HTTP event",
        )
        require(record["method"] == "GET", "Incorrect HTTP method")
        require(record["path"] == path, "Incorrect logged path")
        require(record["status_code"] == status_code, "Incorrect status")
        require(record["level"] == level, "Incorrect log severity")

        duration = record["duration_ms"]

        require(
            isinstance(duration, (int, float))
            and not isinstance(duration, bool)
            and math.isfinite(duration)
            and duration >= 0,
            "Invalid request duration",
        )

    report("Structured HTTP logging and request correlation")
    report("Sensitive query parameter exclusion")

    events = [record.get("event") for record in records]

    require(
        events.count("application_started") == 1,
        "Expected exactly one application startup event",
    )
    require(
        events.count("application_stopped") == 1,
        "Expected exactly one application shutdown event",
    )
    require(
        events.index("application_started") < events.index("application_stopped"),
        "Unexpected lifecycle event order",
    )

    report("Application startup and graceful shutdown logging")


def verify_cleanup() -> None:
    label = f"label=com.docker.compose.project={PROJECT_NAME}"

    containers = run_command(
        "docker",
        "ps",
        "-aq",
        "--filter",
        label,
    )

    networks = run_command(
        "docker",
        "network",
        "ls",
        "-q",
        "--filter",
        label,
    )

    require(not containers, "Smoke test containers remain")
    require(not networks, "Smoke test networks remain")

    report("Container and network cleanup")


def main() -> None:
    print(f"Smoke test project: {PROJECT_NAME}", flush=True)

    compose("config", "--quiet")
    report("Docker Compose configuration")

    secret = f"smoke-secret-{uuid4().hex}"

    try:
        compose(
            "up",
            "-d",
            "--build",
            "--wait",
            "--wait-timeout",
            "60",
            timeout=600,
        )

        report("Docker image build and service startup")

        verify_container()
        verify_configuration()

        expected_requests = verify_http_responses(secret)

        compose("stop")

        verify_logs(expected_requests, secret)

    finally:
        compose("down", timeout=90)
        verify_cleanup()

    print("\nAll container smoke tests passed.", flush=True)


if __name__ == "__main__":
    main()
