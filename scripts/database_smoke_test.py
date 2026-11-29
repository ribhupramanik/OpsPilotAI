import json
import os
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

COMPOSE_COMMAND = (
    "docker",
    "compose",
    "-f",
    "compose.yaml",
    "-f",
    "compose.database.yaml",
)

TEST_PASSWORD = "opspilot-smoke-placeholder-password"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def load_compose_configuration() -> dict:
    environment = {
        **os.environ,
        "OPSPILOT_POSTGRES_PASSWORD": TEST_PASSWORD,
    }

    result = subprocess.run(
        (*COMPOSE_COMMAND, "config", "--format", "json"),
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )

    return json.loads(result.stdout)


def verify_database_configuration() -> None:
    configuration = load_compose_configuration()

    services = configuration.get("services", {})

    require(
        "postgres" in services,
        "PostgreSQL service is missing from Docker Compose",
    )

    postgres = services["postgres"]
    environment = postgres.get("environment", {})

    require(
        environment.get("POSTGRES_DB") == "opspilot",
        "Unexpected PostgreSQL database name",
    )

    require(
        environment.get("POSTGRES_USER") == "opspilot_admin",
        "Unexpected PostgreSQL administrator",
    )

    require(
        environment.get("POSTGRES_PASSWORD") == TEST_PASSWORD,
        "PostgreSQL password injection is not configured",
    )

    require(
        environment.get("POSTGRES_HOST_AUTH_METHOD") == "scram-sha-256",
        "Secure PostgreSQL host authentication is not configured",
    )

    require(
        environment.get("POSTGRES_INITDB_ARGS")
        == "--auth-host=scram-sha-256 --auth-local=scram-sha-256",
        "Secure PostgreSQL initialization authentication is missing",
    )

    ports = postgres.get("ports", [])

    require(
        len(ports) == 1
        and ports[0].get("host_ip") == "127.0.0.1"
        and str(ports[0].get("published")) == "5433"
        and ports[0].get("target") == 5432,
        "Incorrect PostgreSQL port configuration",
    )

    volumes = postgres.get("volumes", [])

    require(
        any(
            volume.get("type") == "volume"
            and volume.get("source") == "postgres_data"
            and volume.get("target") == "/var/lib/postgresql/data"
            for volume in volumes
        ),
        "PostgreSQL persistent storage is not configured",
    )

    require(
        "control" in postgres.get("networks", {}),
        "PostgreSQL control plane network is missing",
    )

    require(
        "control" in services["api"].get("networks", {}),
        "API is not connected to the control plane network",
    )

    require(
        bool(postgres.get("healthcheck", {}).get("test")),
        "PostgreSQL health check is missing",
    )

    print("PASS: PostgreSQL infrastructure configuration")


def main() -> None:
    verify_database_configuration()


if __name__ == "__main__":
    main()
