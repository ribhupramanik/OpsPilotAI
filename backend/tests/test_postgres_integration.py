import os
import secrets
import subprocess
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, pool, text
from sqlalchemy.exc import DBAPIError

from app.core.config import PROJECT_ROOT, Settings
from app.core.database import (
    create_database_engine,
    create_session_factory,
    session_scope,
)
from app.core.database_config import DatabaseSettings
from app.core.migration_config import (
    MigrationDatabaseSettings,
    build_migration_database_url,
)
from app.main import create_app
from app.models import Incident

pytestmark = pytest.mark.skipif(
    os.environ.get("OPSPILOT_RUN_POSTGRES_INTEGRATION") != "1",
    reason="PostgreSQL integration testing is not enabled",
)


@pytest.fixture(scope="module")
def postgres_migrator_password():
    return secrets.token_hex(24)


@pytest.fixture(scope="module")
def postgres_infrastructure(postgres_migrator_password):
    project = f"opspilot-integration-{uuid4().hex[:12]}"

    admin_password = secrets.token_hex(24)
    migrator_password = postgres_migrator_password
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


def test_incident_migration_lifecycle(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
):
    settings, _ = postgres_infrastructure

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_HOST",
        settings.host,
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PORT",
        str(settings.port),
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_DATABASE",
        settings.database,
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        postgres_migrator_password,
    )

    config = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))

    migration_settings = MigrationDatabaseSettings(
        _env_file=None,
    )

    migration_engine = create_engine(
        build_migration_database_url(migration_settings),
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": 5},
        hide_parameters=True,
    )

    app_engine = create_database_engine(settings)

    try:
        assert not inspect(migration_engine).has_table(
            "incidents",
            schema="opspilot",
        )

        command.upgrade(config, "head")

        assert inspect(migration_engine).has_table(
            "incidents",
            schema="opspilot",
        )

        with migration_engine.connect() as connection:
            assert (
                connection.execute(text("SELECT current_user")).scalar_one()
                == "opspilot_migrator"
            )

            assert (
                connection.execute(
                    text("SELECT version_num FROM opspilot_migrations.alembic_version")
                ).scalar_one()
                == "0001_create_incidents"
            )

        command.upgrade(config, "head")

        factory = create_session_factory(app_engine)

        with session_scope(factory) as session:
            incident = Incident(
                title="Elevated API error rate",
                description="HTTP 500 responses exceeded threshold",
                service_name="demo-api",
                severity="high",
            )

            session.add(incident)
            session.commit()

            incident_id = incident.id

            assert incident_id is not None
            assert incident.status == "open"
            assert incident.created_at is not None
            assert incident.created_at.utcoffset() is not None

        with session_scope(factory) as session:
            stored_incident = session.get(
                Incident,
                incident_id,
            )

            assert stored_incident is not None
            assert stored_incident.title == "Elevated API error rate"
            assert stored_incident.service_name == "demo-api"
            assert stored_incident.severity == "high"
            assert stored_incident.status == "open"

            stored_incident.status = "investigating"

            session.commit()

        with session_scope(factory) as session:
            stored_incident = session.get(
                Incident,
                incident_id,
            )

            assert stored_incident.status == "investigating"

        invalid_values = (
            {
                "severity": "unknown",
                "status": "open",
            },
            {
                "severity": "high",
                "status": "invalid",
            },
        )

        for values in invalid_values:
            with pytest.raises(DBAPIError) as error:
                with session_scope(factory) as session:
                    session.add(
                        Incident(
                            title="Invalid incident",
                            service_name="demo-api",
                            **values,
                        )
                    )

                    session.commit()

            assert error.value.orig.sqlstate == "23514"

        with app_engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM opspilot.incidents")
                ).scalar_one()
                == 1
            )

        with app_engine.connect() as connection:
            with pytest.raises(DBAPIError) as error:
                connection.execute(
                    text("SELECT version_num FROM opspilot_migrations.alembic_version")
                )

            assert error.value.orig.sqlstate == "42501"

        with migration_engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE opspilot.integration_probe "
                    "SET SCHEMA opspilot_migrations"
                )
            )

        try:
            command.check(config)
        finally:
            with migration_engine.begin() as connection:
                connection.execute(
                    text(
                        "ALTER TABLE "
                        "opspilot_migrations.integration_probe "
                        "SET SCHEMA opspilot"
                    )
                )

        command.downgrade(config, "base")

        assert not inspect(migration_engine).has_table(
            "incidents",
            schema="opspilot",
        )

        with migration_engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM opspilot_migrations.alembic_version")
                ).scalar_one()
                == 0
            )

        command.upgrade(config, "head")

        assert inspect(migration_engine).has_table(
            "incidents",
            schema="opspilot",
        )

        with app_engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM opspilot.incidents")
                ).scalar_one()
                == 0
            )

        with migration_engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT version_num FROM opspilot_migrations.alembic_version")
                ).scalar_one()
                == "0001_create_incidents"
            )

    finally:
        app_engine.dispose()
        migration_engine.dispose()


def test_containerized_migration_service(postgres_infrastructure):
    settings, compose = postgres_infrastructure

    def migration_compose(*arguments):
        compose(
            "-f",
            "compose.migrations.yaml",
            *arguments,
        )

    migration_compose("build", "migrate")

    migration_compose(
        "run",
        "--rm",
        "--no-deps",
        "migrate",
        "downgrade",
        "base",
    )

    app_engine = create_database_engine(settings)

    try:
        assert not inspect(app_engine).has_table(
            "incidents",
            schema="opspilot",
        )

        migration_compose(
            "run",
            "--rm",
            "--no-deps",
            "migrate",
        )

        assert inspect(app_engine).has_table(
            "incidents",
            schema="opspilot",
        )

        migration_compose(
            "run",
            "--rm",
            "--no-deps",
            "migrate",
        )

        migration_compose(
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "migrate",
            "-c",
            """
import os

from sqlalchemy import create_engine, text

from app.core.migration_config import (
    MigrationDatabaseSettings,
    build_migration_database_url,
)

assert os.getuid() != 0

assert "OPSPILOT_POSTGRES_APP_PASSWORD" not in os.environ
assert "OPSPILOT_POSTGRES_PASSWORD" not in os.environ
assert "POSTGRES_PASSWORD" not in os.environ

settings = MigrationDatabaseSettings()

assert settings.host == "postgres"
assert settings.port == 5432
assert settings.username == "opspilot_migrator"

engine = create_engine(
    build_migration_database_url(settings),
    connect_args={"connect_timeout": 5},
    hide_parameters=True,
)

try:
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT current_user")
        ).scalar_one() == "opspilot_migrator"

        assert connection.execute(
            text(
                "SELECT version_num "
                "FROM opspilot_migrations.alembic_version"
            )
        ).scalar_one() == "0001_create_incidents"
finally:
    engine.dispose()

print("PASS: Containerized migration identity and credentials")
""",
        )

        with app_engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM opspilot.incidents")
                ).scalar_one()
                == 0
            )

            with pytest.raises(DBAPIError) as error:
                connection.execute(
                    text("SELECT version_num FROM opspilot_migrations.alembic_version")
                )

            assert error.value.orig.sqlstate == "42501"

    finally:
        app_engine.dispose()
