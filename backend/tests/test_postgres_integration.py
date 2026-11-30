import os
import secrets
import subprocess
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import PROJECT_ROOT, Settings
from app.core.database import create_database_engine, session_scope
from app.core.database_config import DatabaseSettings
from app.main import create_app

pytestmark = pytest.mark.skipif(
    os.environ.get("OPSPILOT_RUN_POSTGRES_INTEGRATION") != "1",
    reason="PostgreSQL integration testing is not enabled",
)


@pytest.fixture(scope="module")
def postgres_infrastructure():
    project = f"opspilot-integration-{uuid4().hex[:12]}"

    admin_password = secrets.token_hex(24)
    migrator_password = secrets.token_hex(24)
    app_password = secrets.token_hex(24)

    environment = {
        **os.environ,
        "OPSPILOT_POSTGRES_PASSWORD": admin_password,
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD": migrator_password,
        "OPSPILOT_POSTGRES_APP_PASSWORD": app_password,
    }

    def compose(*args, input_sql=None):
        subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                project,
                "-f",
                "compose.yaml",
                "-f",
                "compose.database.yaml",
                *args,
            ],
            cwd=PROJECT_ROOT,
            env=environment,
            input=input_sql,
            text=True,
            check=True,
            timeout=300,
        )

    settings = DatabaseSettings(
        host="127.0.0.1",
        port=5433,
        database="opspilot",
        username="opspilot_app",
        app_password=app_password,
        _env_file=None,
    )

    try:
        compose(
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "90",
            "postgres",
        )

        compose(
            "exec",
            "-T",
            "postgres",
            "sh",
            "-ec",
            'PGPASSWORD="$OPSPILOT_POSTGRES_MIGRATOR_PASSWORD" '
            "psql -X "
            "--host=127.0.0.1 "
            "--username=opspilot_migrator "
            "--dbname=opspilot "
            "--no-password "
            "--set=ON_ERROR_STOP=1",
            input_sql=(
                "CREATE TABLE opspilot.integration_probe "
                "(id INTEGER PRIMARY KEY, value TEXT NOT NULL);"
            ),
        )

        yield settings, compose
    finally:
        compose(
            "down",
            "--volumes",
            "--remove-orphans",
        )


@pytest.fixture
def configured_application(postgres_infrastructure):
    database_settings, _ = postgres_infrastructure

    return create_app(
        settings=Settings(
            environment="testing",
            _env_file=None,
        ),
        database_settings=database_settings,
    )


def test_postgres_authentication_and_connection_reuse(
    configured_application,
):
    application = configured_application

    with TestClient(application) as client:
        response = client.get("/ready")

        assert response.status_code == 200
        assert response.json() == {
            "status": "ready",
            "service": "opspilot-api",
            "database": "available",
        }

        factory = application.state.session_factory

        with session_scope(factory) as session:
            identity = session.execute(
                text("SELECT current_user, current_database(), current_schema()")
            ).one()

            first_pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()

        assert identity == (
            "opspilot_app",
            "opspilot",
            "opspilot",
        )

        with session_scope(factory) as session:
            second_pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()

        assert first_pid == second_pid

        assert client.get("/health").status_code == 200


def test_postgres_transaction_management(
    configured_application,
):
    application = configured_application

    with TestClient(application):
        factory = application.state.session_factory

        with session_scope(factory) as session:
            session.execute(
                text(
                    "INSERT INTO opspilot.integration_probe "
                    "(id, value) VALUES (:id, :value)"
                ),
                {"id": 1, "value": "committed"},
            )

            session.commit()

        with session_scope(factory) as session:
            session.execute(
                text(
                    "INSERT INTO opspilot.integration_probe "
                    "(id, value) VALUES (:id, :value)"
                ),
                {"id": 2, "value": "uncommitted"},
            )

        with pytest.raises(
            RuntimeError,
            match="Simulated transaction failure",
        ):
            with session_scope(factory) as session:
                session.execute(
                    text(
                        "INSERT INTO opspilot.integration_probe "
                        "(id, value) VALUES (:id, :value)"
                    ),
                    {"id": 3, "value": "rolled_back"},
                )

                raise RuntimeError("Simulated transaction failure")

        with session_scope(factory) as session:
            records = session.execute(
                text("SELECT id, value FROM opspilot.integration_probe ORDER BY id")
            ).all()

        assert records == [(1, "committed")]


def test_postgres_outage_detection_and_recovery(
    configured_application,
    postgres_infrastructure,
):
    application = configured_application
    _, compose = postgres_infrastructure

    with TestClient(application) as client:
        initial_response = client.get("/ready")

        assert initial_response.status_code == 200
        assert initial_response.json()["database"] == "available"

        compose("stop", "postgres")

        try:
            outage_response = client.get("/ready")

            assert outage_response.status_code == 503
            assert outage_response.json() == {
                "status": "not_ready",
                "service": "opspilot-api",
                "database": "unavailable",
            }

            assert client.get("/health").status_code == 200
        finally:
            compose(
                "up",
                "-d",
                "--wait",
                "--wait-timeout",
                "90",
                "postgres",
            )

        recovered_response = client.get("/ready")

        assert recovered_response.status_code == 200
        assert recovered_response.json() == {
            "status": "ready",
            "service": "opspilot-api",
            "database": "available",
        }

        assert client.get("/health").status_code == 200


def test_containerized_api_database_integration(
    postgres_infrastructure,
):
    _, compose = postgres_infrastructure

    compose(
        "up",
        "-d",
        "--build",
        "--wait",
        "--wait-timeout",
        "90",
        "api",
    )

    with httpx.Client(
        base_url="http://127.0.0.1:8001",
        timeout=15.0,
        trust_env=False,
    ) as client:
        health_response = client.get("/health")
        readiness_response = client.get("/ready")

        assert health_response.status_code == 200
        assert readiness_response.status_code == 200

        assert readiness_response.json() == {
            "status": "ready",
            "service": "opspilot-api",
            "database": "available",
        }

        compose("stop", "postgres")

        try:
            outage_response = client.get("/ready")

            assert outage_response.status_code == 503
            assert outage_response.json() == {
                "status": "not_ready",
                "service": "opspilot-api",
                "database": "unavailable",
            }

            assert client.get("/health").status_code == 200
        finally:
            compose(
                "up",
                "-d",
                "--wait",
                "--wait-timeout",
                "90",
                "postgres",
            )

        recovered_response = client.get("/ready")

        assert recovered_response.status_code == 200
        assert recovered_response.json() == {
            "status": "ready",
            "service": "opspilot-api",
            "database": "available",
        }

        assert client.get("/health").status_code == 200


def test_migration_schema_isolation(postgres_infrastructure):
    settings, compose = postgres_infrastructure

    def migration_sql(statement):
        compose(
            "exec",
            "-T",
            "postgres",
            "sh",
            "-ec",
            (
                'export PGPASSWORD="$OPSPILOT_POSTGRES_MIGRATOR_PASSWORD"; '
                "exec psql -X "
                "--host=127.0.0.1 "
                "--username=opspilot_migrator "
                "--dbname=opspilot "
                "--no-password "
                "--set=ON_ERROR_STOP=1 "
                '--command="$1"'
            ),
            "sh",
            statement,
        )

    migration_sql(
        """
        DO $check$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_namespace
                WHERE nspname = 'opspilot_migrations'
                AND pg_get_userbyid(nspowner) = 'opspilot_migrator'
            ) THEN
                RAISE EXCEPTION 'Migration schema missing or incorrectly owned';
            END IF;

            IF NOT has_schema_privilege(
                current_user, 'opspilot_migrations', 'USAGE'
            ) OR NOT has_schema_privilege(
                current_user, 'opspilot_migrations', 'CREATE'
            ) THEN
                RAISE EXCEPTION 'Migration role lacks schema privileges';
            END IF;

            IF has_schema_privilege(
                'opspilot_app', 'opspilot_migrations', 'USAGE'
            ) OR has_schema_privilege(
                'opspilot_app', 'opspilot_migrations', 'CREATE'
            ) THEN
                RAISE EXCEPTION 'Application role has migration schema privileges';
            END IF;

            IF has_schema_privilege(
                'public', 'opspilot_migrations', 'USAGE'
            ) OR has_schema_privilege(
                'public', 'opspilot_migrations', 'CREATE'
            ) THEN
                RAISE EXCEPTION 'Migration schema exposes public privileges';
            END IF;
        END
        $check$;
        """
    )

    migration_sql(
        """
        CREATE TABLE opspilot_migrations.permission_probe (
            version_num VARCHAR(32) PRIMARY KEY
        );

        INSERT INTO opspilot_migrations.permission_probe
        VALUES ('test_revision');
        """
    )

    try:
        engine = create_database_engine(settings)

        try:
            prohibited_statements = (
                "SELECT * FROM opspilot_migrations.permission_probe",
                """
                INSERT INTO opspilot_migrations.permission_probe
                VALUES ('unauthorized')
                """,
                """
                UPDATE opspilot_migrations.permission_probe
                SET version_num = 'unauthorized'
                """,
                "DELETE FROM opspilot_migrations.permission_probe",
                """
                CREATE TABLE opspilot_migrations.unauthorized (
                    id INTEGER
                )
                """,
                "DROP TABLE opspilot_migrations.permission_probe",
            )

            for statement in prohibited_statements:
                with engine.connect() as connection:
                    with pytest.raises(DBAPIError) as error:
                        connection.execute(text(statement))

                    assert error.value.orig.sqlstate == "42501"

            with engine.connect() as connection:
                assert connection.execute(text("SELECT 1")).scalar_one() == 1

        finally:
            engine.dispose()

    finally:
        migration_sql("DROP TABLE opspilot_migrations.permission_probe")
