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
TEST_MIGRATOR_PASSWORD = "opspilot-smoke-placeholder-migrator-password"
TEST_APP_PASSWORD = "opspilot-smoke-placeholder-app-password"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def load_compose_configuration() -> dict:
    environment = {
        **os.environ,
        "OPSPILOT_POSTGRES_PASSWORD": TEST_PASSWORD,
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD": TEST_MIGRATOR_PASSWORD,
        "OPSPILOT_POSTGRES_APP_PASSWORD": TEST_APP_PASSWORD,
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
        environment.get("OPSPILOT_POSTGRES_MIGRATOR_PASSWORD")
        == TEST_MIGRATOR_PASSWORD,
        "Migration role password injection is not configured",
    )

    require(
        environment.get("OPSPILOT_POSTGRES_APP_PASSWORD") == TEST_APP_PASSWORD,
        "Application role password injection is not configured",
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
        any(
            volume.get("type") == "bind"
            and volume.get("target") == "/docker-entrypoint-initdb.d"
            and volume.get("read_only") is True
            and Path(volume["source"])
            == PROJECT_ROOT / "infrastructure" / "postgres" / "init"
            for volume in volumes
        ),
        "PostgreSQL initialization directory is not mounted read-only",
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
    credentials = {
        "OPSPILOT_POSTGRES_PASSWORD": TEST_PASSWORD,
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD": TEST_MIGRATOR_PASSWORD,
        "OPSPILOT_POSTGRES_APP_PASSWORD": TEST_APP_PASSWORD,
    }

    expected_errors = {
        "OPSPILOT_POSTGRES_PASSWORD": "PostgreSQL password is required",
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD": (
            "PostgreSQL migrator password is required"
        ),
        "OPSPILOT_POSTGRES_APP_PASSWORD": (
            "PostgreSQL application password is required"
        ),
    }

    for variable, expected_error in expected_errors.items():
        environment = {
            **os.environ,
            **credentials,
            variable: "",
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
            f"Compose accepted an empty password for {variable}",
        )

        require(
            expected_error in result.stderr,
            f"Compose rejected {variable} for an unexpected reason",
        )

    print("PASS: All missing PostgreSQL role passwords rejected")


def verify_database_runtime() -> None:
    project = f"opspilot-db-smoke-{uuid4().hex[:12]}"
    client_name = f"{project}-client"
    network_name = f"{project}_control"
    password = secrets.token_hex(24)
    migrator_password = secrets.token_hex(24)
    app_password = secrets.token_hex(24)

    environment = {
        **os.environ,
        "OPSPILOT_POSTGRES_PASSWORD": password,
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD": migrator_password,
        "OPSPILOT_POSTGRES_APP_PASSWORD": app_password,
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
            error = result.stderr

            for credential in (
                password,
                migrator_password,
                app_password,
            ):
                error = error.replace(
                    credential,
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

    def role_sql(
        role: str,
        statement: str,
        allow_failure: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return dc(
            "exec",
            "-T",
            "postgres",
            "sh",
            "-ec",
            (
                'case "$1" in '
                "opspilot_migrator) "
                'export PGPASSWORD="$OPSPILOT_POSTGRES_MIGRATOR_PASSWORD";; '
                "opspilot_app) "
                'export PGPASSWORD="$OPSPILOT_POSTGRES_APP_PASSWORD";; '
                "*) exit 2;; "
                "esac; "
                "exec psql "
                "-X -Atq "
                "-h 127.0.0.1 "
                '-U "$1" '
                '-d "$POSTGRES_DB" '
                "-w -v ON_ERROR_STOP=1 "
                '-v VERBOSITY=verbose -c "$2"'
            ),
            "sh",
            role,
            statement,
            allow_failure=allow_failure,
        )

    def role_query(role: str, statement: str) -> str:
        return role_sql(role, statement).stdout.strip()

    def require_permission_denied(statement: str) -> None:
        result = role_sql(
            "opspilot_app",
            statement,
            allow_failure=True,
        )

        require(
            result.returncode != 0,
            f"Application role unexpectedly permitted: {statement}",
        )

        require(
            "42501" in result.stderr,
            f"Operation failed for an unexpected reason: {statement}",
        )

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

    def peer_sql(
        image: str,
        statement: str,
        wrong_password: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return run_command(
            "docker",
            "run",
            "--rm",
            "--name",
            client_name,
            "--network",
            network_name,
            "--env",
            "OPSPILOT_POSTGRES_APP_PASSWORD",
            "--entrypoint",
            "sh",
            image,
            "-ec",
            (
                'export PGPASSWORD="$OPSPILOT_POSTGRES_APP_PASSWORD"; '
                'if [ "$1" = "wrong" ]; then '
                'export PGPASSWORD="intentionally-incorrect-password"; '
                "fi; "
                "export PGCONNECT_TIMEOUT=5; "
                "exec psql "
                "-X -Atq "
                "-h postgres "
                "-p 5432 "
                "-U opspilot_app "
                "-d opspilot "
                '-w -v ON_ERROR_STOP=1 -c "$2"'
            ),
            "sh",
            "wrong" if wrong_password else "correct",
            statement,
            allow_failure=wrong_password,
            timeout=120,
        )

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

        require(
            query(
                "SELECT COUNT(*) FROM pg_roles "
                "WHERE rolname IN "
                "('opspilot_migrator', 'opspilot_app');"
            )
            == "2",
            "Required restricted PostgreSQL roles are missing",
        )

        print("PASS: Restricted PostgreSQL roles exist")

        require(
            query(
                "SELECT COUNT(*) FROM pg_roles "
                "WHERE rolname IN "
                "('opspilot_migrator', 'opspilot_app') "
                "AND rolcanlogin "
                "AND NOT rolsuper "
                "AND NOT rolcreatedb "
                "AND NOT rolcreaterole "
                "AND NOT rolreplication "
                "AND NOT rolbypassrls;"
            )
            == "2",
            "Restricted roles have incorrect administrative privileges",
        )

        require(
            query(
                "SELECT COUNT(*) FROM pg_auth_members "
                "WHERE member IN ("
                "SELECT oid FROM pg_roles "
                "WHERE rolname IN "
                "('opspilot_migrator', 'opspilot_app')"
                ");"
            )
            == "0",
            "Restricted roles have unexpected role memberships",
        )

        print("PASS: Restricted roles have no administrative privileges")

        for role in (
            "opspilot_migrator",
            "opspilot_app",
        ):
            require(
                role_query(role, "SELECT current_user;") == role,
                f"Authentication failed for {role}",
            )

            require(
                role_query(role, "SELECT current_database();") == "opspilot",
                f"Incorrect database for {role}",
            )

        print("PASS: Independent restricted role authentication")

        require(
            query(
                "SELECT pg_get_userbyid(nspowner) "
                "FROM pg_namespace "
                "WHERE nspname = 'opspilot';"
            )
            == "opspilot_migrator",
            "Application schema has incorrect ownership",
        )

        role_sql(
            "opspilot_migrator",
            "CREATE TABLE opspilot.role_smoke_probe ("
            "id BIGSERIAL PRIMARY KEY, "
            "value TEXT NOT NULL"
            ");",
        )

        role_sql(
            "opspilot_migrator",
            "ALTER TABLE opspilot.role_smoke_probe ADD COLUMN description TEXT;",
        )

        print("PASS: Migration role schema management permissions")

        record_id = role_query(
            "opspilot_app",
            "INSERT INTO opspilot.role_smoke_probe (value) "
            "VALUES ('initial_value') RETURNING id;",
        )

        require(
            record_id == "1",
            "Application role could not insert a record",
        )

        require(
            role_query(
                "opspilot_app",
                "SELECT value FROM opspilot.role_smoke_probe WHERE id = 1;",
            )
            == "initial_value",
            "Application role could not read a record",
        )

        require(
            role_query(
                "opspilot_app",
                "UPDATE opspilot.role_smoke_probe "
                "SET value = 'updated_value' "
                "WHERE id = 1 RETURNING value;",
            )
            == "updated_value",
            "Application role could not update a record",
        )

        require(
            role_query(
                "opspilot_app",
                "DELETE FROM opspilot.role_smoke_probe WHERE id = 1 RETURNING id;",
            )
            == "1",
            "Application role could not delete a record",
        )

        print("PASS: Application role CRUD and sequence permissions")

        denied_statements = (
            "CREATE TABLE opspilot.unauthorized_table (id INTEGER);",
            "CREATE TABLE public.unauthorized_table (id INTEGER);",
            "ALTER TABLE opspilot.role_smoke_probe ADD COLUMN unauthorized TEXT;",
            "DROP TABLE opspilot.role_smoke_probe;",
            "TRUNCATE TABLE opspilot.role_smoke_probe;",
            "CREATE DATABASE unauthorized_database;",
            "CREATE ROLE unauthorized_role;",
            "CREATE SCHEMA unauthorized_schema;",
            "CREATE TEMP TABLE unauthorized_temp (id INTEGER);",
            "SET ROLE opspilot_admin;",
            "SET ROLE opspilot_migrator;",
        )

        for statement in denied_statements:
            require_permission_denied(statement)

        print("PASS: Application role unauthorized operations rejected")

        role_sql(
            "opspilot_migrator",
            "DROP TABLE opspilot.role_smoke_probe;",
        )

        require(
            query(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = 'opspilot' "
                "AND table_name = 'role_smoke_probe';"
            )
            == "0",
            "Migration role could not remove its own table",
        )

        print("PASS: Migration role table removal permissions")

        dc(
            "up",
            "-d",
            "--build",
            "--wait",
            "--wait-timeout",
            "60",
            "api",
            timeout=600,
        )

        api_id = dc("ps", "-q", "api").stdout.strip()

        require(
            bool(api_id),
            "OpsPilotAI API container not found",
        )

        api_container = inspect_container(api_id)
        postgres_container = inspect_container(get_container_id())

        api_networks = api_container["NetworkSettings"]["Networks"]
        postgres_networks = postgres_container["NetworkSettings"]["Networks"]

        require(
            set(api_networks) == {network_name},
            "API container has unexpected network membership",
        )

        require(
            set(postgres_networks) == {network_name},
            "PostgreSQL container has unexpected network membership",
        )

        require(
            api_networks[network_name]["NetworkID"]
            == postgres_networks[network_name]["NetworkID"],
            "API and PostgreSQL are not connected to the same network",
        )

        print("PASS: Dedicated control plane network membership")

        port_bindings = postgres_container["HostConfig"]["PortBindings"]

        require(
            port_bindings.get("5432/tcp")
            == [
                {
                    "HostIp": "127.0.0.1",
                    "HostPort": "5433",
                }
            ],
            "PostgreSQL port is not restricted to localhost",
        )

        print("PASS: PostgreSQL localhost-only port binding")

        result = dc(
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            (
                "import socket\n"
                "socket.getaddrinfo('postgres', 5432)\n"
                "with socket.create_connection("
                "('postgres', 5432), timeout=5):\n"
                "    print('connected')\n"
            ),
        )

        require(
            result.stdout.strip() == "connected",
            "API could not establish a connection to PostgreSQL",
        )

        print("PASS: API-to-PostgreSQL DNS and TCP connectivity")

        postgres_image = postgres_container["Config"]["Image"]

        result = peer_sql(
            postgres_image,
            "SELECT current_user, current_database();",
        )

        require(
            result.stdout.strip() == "opspilot_app|opspilot",
            "Inter-container database authentication failed",
        )

        print("PASS: Inter-container application role authentication")

        result = peer_sql(
            postgres_image,
            "SELECT 1;",
            wrong_password=True,
        )

        require(
            result.returncode != 0,
            "Incorrect inter-container database password was accepted",
        )

        require(
            "password authentication failed" in result.stderr.lower(),
            "Inter-container authentication failed for an unexpected reason",
        )

        print("PASS: Incorrect inter-container password rejected")

        api_environment_keys = {
            entry.split("=", 1)[0] for entry in api_container["Config"]["Env"]
        }

        for credential in (
            "POSTGRES_PASSWORD",
            "OPSPILOT_POSTGRES_PASSWORD",
            "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        ):
            require(
                credential not in api_environment_keys,
                f"Privileged database credential exposed to API: {credential}",
            )

        print("PASS: Privileged database credentials excluded from API")

    finally:
        run_command(
            "docker",
            "rm",
            "-f",
            client_name,
            allow_failure=True,
        )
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

        clients = run_command(
            "docker",
            "ps",
            "-aq",
            "--filter",
            f"name={client_name}",
        ).stdout.strip()

        require(
            not clients,
            "Temporary PostgreSQL client containers remain",
        )

        print("PASS: Database container, network and volume cleanup")


def main() -> None:
    verify_database_configuration()
    verify_missing_password_rejected()
    verify_database_runtime()

    print("\nAll PostgreSQL smoke tests passed.", flush=True)


if __name__ == "__main__":
    main()
