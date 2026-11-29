import json
import os
import secrets
import subprocess
from pathlib import Path
from uuid import uuid4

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


def verify_missing_password_rejected() -> None:
    environment = {
        **os.environ,
        "OPSPILOT_POSTGRES_PASSWORD": "",
    }

    result = subprocess.run(
        (*COMPOSE_COMMAND, "config", "--quiet"),
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    require(
        result.returncode != 0,
        "Compose accepted an empty PostgreSQL password",
    )

    require(
        "PostgreSQL password is required" in result.stderr,
        "Compose failed for an unexpected reason",
    )

    print("PASS: Missing PostgreSQL password rejected")


def verify_database_runtime() -> None:
    project = f"opspilot-db-smoke-{uuid4().hex[:12]}"
    password = secrets.token_hex(24)

    environment = {
        **os.environ,
        "OPSPILOT_POSTGRES_PASSWORD": password,
    }

    compose_command = (
        *COMPOSE_COMMAND,
        "-p",
        project,
    )

    print(f"Database smoke test project: {project}", flush=True)

    def run_command(
        *args: str,
        allow_failure: bool = False,
        timeout: int = 60,
    ) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            args,
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

        if result.returncode != 0 and not allow_failure:
            error = result.stderr.replace(
                password,
                "[REDACTED]",
            )

            raise RuntimeError(
                f"Command failed with exit code {result.returncode}\n{error}"
            )

        return result

    def dc(
        *args: str,
        allow_failure: bool = False,
        timeout: int = 60,
    ) -> subprocess.CompletedProcess[str]:
        return run_command(
            *compose_command,
            *args,
            allow_failure=allow_failure,
            timeout=timeout,
        )

    def sql(
        *args: str,
        wrong_password: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return dc(
            "exec",
            "-T",
            "postgres",
            "sh",
            "-ec",
            (
                'export PGPASSWORD="$POSTGRES_PASSWORD"; '
                'if [ "$1" = "wrong" ]; then '
                'export PGPASSWORD="intentionally-incorrect-password"; '
                "fi; "
                "shift; "
                "exec psql "
                "-h 127.0.0.1 "
                '-U "$POSTGRES_USER" '
                '-d "$POSTGRES_DB" '
                '-w -v ON_ERROR_STOP=1 "$@"'
            ),
            "sh",
            "wrong" if wrong_password else "correct",
            *args,
            allow_failure=wrong_password,
        )

    def query(statement: str) -> str:
        return sql("-Atc", statement).stdout.strip()

    def get_container_id() -> str:
        container_id = dc("ps", "-q", "postgres").stdout.strip()

        require(
            bool(container_id),
            "PostgreSQL container not found",
        )

        return container_id

    def inspect_container(container_id: str) -> dict:
        result = run_command(
            "docker",
            "inspect",
            container_id,
        )

        return json.loads(result.stdout)[0]

    try:
        dc(
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "60",
            "postgres",
            timeout=300,
        )

        container_id = get_container_id()
        container = inspect_container(container_id)

        require(
            container["State"]["Running"],
            "PostgreSQL container is not running",
        )

        require(
            container["State"]["Health"]["Status"] == "healthy",
            "PostgreSQL container is not healthy",
        )

        print("PASS: PostgreSQL startup and health")

        require(
            query("SELECT 1;") == "1",
            "Authenticated database connectivity failed",
        )

        print("PASS: Authenticated database connectivity")

        require(
            query("SELECT current_database();") == "opspilot",
            "Unexpected database name",
        )

        require(
            query("SELECT current_user;") == "opspilot_admin",
            "Unexpected database user",
        )

        print("PASS: Database identity verification")

        require(
            query(
                "SELECT COUNT(*) > 0 AND "
                "BOOL_AND(auth_method = 'scram-sha-256' "
                "AND error IS NULL) "
                "FROM pg_hba_file_rules;"
            )
            == "t",
            "PostgreSQL authentication rules are not secure",
        )

        print("PASS: All authentication rules use SCRAM-SHA-256")

        result = sql(
            "-c",
            "SELECT 1;",
            wrong_password=True,
        )

        require(
            result.returncode != 0,
            "Incorrect PostgreSQL password was accepted",
        )

        require(
            "password authentication failed" in result.stderr.lower(),
            "Incorrect password test failed for an unexpected reason",
        )

        print("PASS: Incorrect password rejected")

        sql(
            "-c",
            "CREATE TABLE smoke_probe (id INTEGER PRIMARY KEY, value TEXT NOT NULL);",
        )

        sql(
            "-c",
            "INSERT INTO smoke_probe VALUES (1, 'persistence_verified');",
        )

        require(
            query("SELECT value FROM smoke_probe WHERE id = 1;")
            == "persistence_verified",
            "Database write and read verification failed",
        )

        print("PASS: Database write and read verification")

        original_id = get_container_id()

        dc(
            "up",
            "-d",
            "--force-recreate",
            "--wait",
            "--wait-timeout",
            "60",
            "postgres",
            timeout=300,
        )

        recreated_id = get_container_id()

        require(
            original_id != recreated_id,
            "PostgreSQL container was not recreated",
        )

        require(
            query("SELECT value FROM smoke_probe WHERE id = 1;")
            == "persistence_verified",
            "Database contents did not survive recreation",
        )

        print("PASS: Data persistence across container recreation")

        container = inspect_container(recreated_id)
        host_config = container["HostConfig"]

        require(
            host_config["Memory"] == 536870912,
            "Incorrect PostgreSQL memory limit",
        )

        require(
            host_config["NanoCpus"] == 1000000000,
            "Incorrect PostgreSQL CPU limit",
        )

        require(
            host_config["ShmSize"] == 134217728,
            "Incorrect PostgreSQL shared memory allocation",
        )

        print("PASS: PostgreSQL resource limits")

    finally:
        dc("down", "--volumes", timeout=90)

        label = f"label=com.docker.compose.project={project}"

        containers = run_command(
            "docker",
            "ps",
            "-aq",
            "--filter",
            label,
        ).stdout.strip()

        networks = run_command(
            "docker",
            "network",
            "ls",
            "-q",
            "--filter",
            label,
        ).stdout.strip()

        volumes = run_command(
            "docker",
            "volume",
            "ls",
            "-q",
            "--filter",
            label,
        ).stdout.strip()

        require(not containers, "Database smoke test containers remain")
        require(not networks, "Database smoke test networks remain")
        require(not volumes, "Database smoke test volumes remain")

        print("PASS: Database container, network and volume cleanup")


def main() -> None:
    verify_database_configuration()
    verify_missing_password_rejected()
    verify_database_runtime()

    print("\nAll PostgreSQL smoke tests passed.", flush=True)


if __name__ == "__main__":
    main()
