import json
import os
import secrets
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from importlib import import_module
from queue import Queue
from threading import Barrier, Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import Response
from fastapi.testclient import TestClient
from groq import APIError
from sqlalchemy import create_engine, event, inspect, pool, select, text
from sqlalchemy import inspect as inspect_database
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError

from app.agents.graph import (
    InvestigationAgent,
    InvestigationExecutionError,
)
from app.agents.repository import InvestigationRepository
from app.agents.schemas import (
    EvidenceRecord,
    Hypothesis,
    InvestigationReport,
    validate_report_evidence,
)
from app.agents.service import InvestigationService
from app.agents.state import initialize_investigation
from app.api.routes import dashboard, investigations, remediation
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
from app.core.operator_config import (
    OperatorSettings,
    get_operator_settings,
)
from app.incidents.detector import IncidentDetector
from app.incidents.repository import IncidentRepository
from app.main import create_app
from app.models import (
    Incident,
    RemediationExecution,
    RemediationRecoveryAttempt,
    RemediationResetIntent,
)
from app.models.investigation import Investigation
from app.models.remediation import RemediationAttempt
from app.models.remediation_approval import RemediationApproval
from app.observability.metrics import OperationalMetricsSnapshot
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.approval_schemas import ApprovalRequest
from app.remediation.approval_service import (
    ApprovalConflictError,
    ApprovalService,
)
from app.remediation.execution_repository import (
    ExecutionConflictError,
    ExecutionRepository,
)
from app.remediation.execution_safety import (
    ExecutionSafetyError,
    validate_execution_eligibility,
)
from app.remediation.execution_schemas import ExecutionRequest
from app.remediation.execution_service import ExecutionService
from app.remediation.fault_client import (
    FaultControlClient,
    FaultState,
)
from app.remediation.integrity import compute_review_fingerprint
from app.remediation.planner import RemediationPlanner
from app.remediation.recovery_attempt_repository import (
    RecoveryAttemptRepository,
)
from app.remediation.recovery_context import (
    reconstruct_recovery_context,
)
from app.remediation.recovery_evidence import RecoveryEvidence
from app.remediation.reset_evidence import ResetEvidence
from app.remediation.reset_intent_repository import ResetIntentRepository
from app.remediation.schemas import RemediationProposal
from app.remediation.service import RemediationService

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


def _verify_incident_persistence(factory):
    timestamp = 1796190895.0

    baseline = OperationalMetricsSnapshot(
        service_name="demo-api",
        evaluation_time=timestamp,
        availability=1.0,
        request_rate=4.8,
        error_rate_percent=0.0,
        p95_latency_seconds=0.0047,
        unavailable={},
    )

    detector = IncidentDetector()

    def observed_at(offset):
        return datetime.fromtimestamp(
            timestamp + offset,
            tz=UTC,
        )

    def make_detection(offset=0, **overrides):
        snapshot = replace(
            baseline,
            evaluation_time=timestamp + offset,
            **overrides,
        )

        return detector.detect(snapshot)

    def persist(offset=0, **overrides):
        detection = make_detection(
            offset,
            **overrides,
        )

        with session_scope(factory) as session:
            repository = IncidentRepository(session)

            incident_ids = repository.persist_detection(detection)

            session.commit()

            return incident_ids

    def load_incident(incident_id):
        with session_scope(factory) as session:
            incident = session.get(Incident, incident_id)

            assert incident is not None

            return incident

    assert persist() == ()

    assert (
        persist(
            availability=None,
            request_rate=None,
            error_rate_percent=None,
            p95_latency_seconds=None,
        )
        == ()
    )

    with session_scope(factory) as session:
        assert len(session.scalars(select(Incident)).all()) == 1

    print("PASS: Healthy and insufficient evidence produce no incidents")

    (incident_id,) = persist(
        error_rate_percent=25.0,
    )

    incident = load_incident(incident_id)

    assert incident.service_name == "demo-api"
    assert incident.incident_kind == "elevated_error_rate"
    assert incident.status == "open"
    assert incident.severity == "high"
    assert incident.first_observed_at == observed_at(0)
    assert incident.last_observed_at == observed_at(0)

    print("PASS: Detected incident persisted")

    repeated_ids = persist(
        15,
        error_rate_percent=30.0,
    )

    assert repeated_ids == (incident_id,)

    incident = load_incident(incident_id)

    assert incident.first_observed_at == observed_at(0)
    assert incident.last_observed_at == observed_at(15)

    print("PASS: Repeated detection deduplicated")

    with session_scope(factory) as session:
        incident = session.get(Incident, incident_id)

        incident.status = "investigating"

        session.commit()

    assert persist(
        30,
        error_rate_percent=100.0,
    ) == (incident_id,)

    incident = load_incident(incident_id)

    assert incident.severity == "critical"
    assert incident.status == "investigating"
    assert incident.last_observed_at == observed_at(30)

    print("PASS: Severity escalated and investigation status preserved")

    assert persist(
        45,
        error_rate_percent=25.0,
    ) == (incident_id,)

    incident = load_incident(incident_id)

    assert incident.severity == "critical"
    assert incident.status == "investigating"
    assert incident.last_observed_at == observed_at(45)

    latest_description = incident.description

    print("PASS: Critical severity preserved")

    assert persist(
        20,
        error_rate_percent=35.0,
    ) == (incident_id,)

    incident = load_incident(incident_id)

    assert incident.first_observed_at == observed_at(0)
    assert incident.last_observed_at == observed_at(45)
    assert incident.description == latest_description

    print("PASS: Out-of-order observation protected")

    with pytest.raises(DBAPIError) as error:
        with session_scope(factory) as session:
            session.add(
                Incident(
                    title="Duplicate active incident",
                    service_name="demo-api",
                    incident_kind="elevated_error_rate",
                    severity="high",
                    status="open",
                    first_observed_at=observed_at(45),
                    last_observed_at=observed_at(45),
                )
            )

            session.commit()

    assert error.value.orig.sqlstate == "23505"

    print("PASS: Database rejects duplicate active incidents")

    simultaneous_ids = persist(
        60,
        error_rate_percent=100.0,
        p95_latency_seconds=1.475,
    )

    assert len(simultaneous_ids) == 2
    assert simultaneous_ids[0] == incident_id
    assert simultaneous_ids[1] != incident_id

    latency_incident = load_incident(simultaneous_ids[1])

    assert latency_incident.incident_kind == "high_latency"
    assert latency_incident.severity == "critical"

    print("PASS: Separate incident kinds can coexist")

    (other_service_id,) = persist(
        60,
        service_name="other-demo-api",
        error_rate_percent=100.0,
    )

    assert other_service_id != incident_id

    assert load_incident(other_service_id).service_name == "other-demo-api"

    print("PASS: Incident identity is scoped to the service")

    with session_scope(factory) as session:
        incident = session.get(Incident, incident_id)

        incident.status = "resolved"

        session.commit()

    (new_incident_id,) = persist(
        90,
        error_rate_percent=25.0,
    )

    assert new_incident_id != incident_id

    previous = load_incident(incident_id)
    current = load_incident(new_incident_id)

    assert previous.status == "resolved"
    assert previous.severity == "critical"
    assert current.status == "open"
    assert current.severity == "high"
    assert current.first_observed_at == observed_at(90)

    print("PASS: Recurrence creates a new incident after resolution")

    invalid_observations = (
        {
            "incident_kind": "high_latency",
            "first_observed_at": None,
            "last_observed_at": observed_at(0),
        },
        {
            "incident_kind": "high_latency",
            "first_observed_at": observed_at(15),
            "last_observed_at": observed_at(0),
        },
        {
            "incident_kind": None,
            "first_observed_at": observed_at(0),
            "last_observed_at": observed_at(0),
        },
    )

    for values in invalid_observations:
        with pytest.raises(DBAPIError) as error:
            with session_scope(factory) as session:
                session.add(
                    Incident(
                        title="Invalid observation",
                        service_name="invalid-service",
                        severity="high",
                        **values,
                    )
                )

                session.commit()

        assert error.value.orig.sqlstate == "23514"

    print("PASS: Database rejects inconsistent observation metadata")

    with pytest.raises(
        RuntimeError,
        match="Simulated persistence failure",
    ):
        with session_scope(factory) as session:
            repository = IncidentRepository(session)

            detection = make_detection(
                100,
                service_name="rollback-service",
                error_rate_percent=100.0,
                p95_latency_seconds=2.0,
            )

            assert len(repository.persist_detection(detection)) == 2

            raise RuntimeError("Simulated persistence failure")

    with session_scope(factory) as session:
        records = session.scalars(
            select(Incident).where(Incident.service_name == "rollback-service")
        ).all()

        assert records == []

    print("PASS: Multiple incident writes rolled back atomically")

    barrier = Barrier(2)

    def concurrent_persist(offset, error_rate):
        with session_scope(factory) as session:
            session.execute(text("SET LOCAL statement_timeout = '15s'"))

            session.execute(text("SET LOCAL lock_timeout = '10s'"))

            detection = make_detection(
                offset,
                service_name="concurrent-service",
                error_rate_percent=error_rate,
            )

            repository = IncidentRepository(session)

            barrier.wait(timeout=10)

            persisted_ids = repository.persist_detection(detection)

            session.commit()

            return persisted_ids

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(
            concurrent_persist,
            120,
            25.0,
        )

        second = executor.submit(
            concurrent_persist,
            135,
            100.0,
        )

        first_ids = first.result(timeout=30)
        second_ids = second.result(timeout=30)

    assert len(first_ids) == 1
    assert first_ids == second_ids

    with session_scope(factory) as session:
        records = session.scalars(
            select(Incident).where(Incident.service_name == "concurrent-service")
        ).all()

        assert len(records) == 1

        incident = records[0]

        assert incident.id == first_ids[0]
        assert incident.incident_kind == "elevated_error_rate"
        assert incident.severity == "critical"
        assert incident.status == "open"
        assert incident.last_observed_at == observed_at(135)
        assert incident.first_observed_at in (
            observed_at(120),
            observed_at(135),
        )

    print("PASS: Concurrent transactions deduplicated atomically")


def _verify_investigation_persistence(
    config,
    migration_engine,
    factory,
):
    command.downgrade(
        config,
        "0002_incident_observations",
    )

    assert not inspect(migration_engine).has_table(
        "investigations",
        schema="opspilot",
    )

    observed_at = datetime.now(UTC)

    incident_id = uuid4()

    with session_scope(factory) as session:
        session.add(
            Incident(
                id=incident_id,
                title="Investigation integration incident",
                service_name="demo-api",
                incident_kind="elevated_error_rate",
                severity="critical",
                status="resolved",
                first_observed_at=observed_at,
                last_observed_at=observed_at,
            )
        )

        session.commit()

    command.upgrade(config, "head")

    assert inspect(migration_engine).has_table(
        "investigations",
        schema="opspilot",
    )

    with session_scope(factory) as session:
        repository = InvestigationRepository(session)

        context = repository.load_context(incident_id)

        assert context.incident_id == incident_id
        assert context.severity == "critical"
        assert context.last_observed_at == observed_at

    print("PASS: Migration 0003 preserves existing incidents")

    evidence = EvidenceRecord(
        evidence_id="E1",
        source="prometheus",
        observed_at=observed_at,
        summary="error_rate_percent=100%",
    )

    report = InvestigationReport(
        status="completed",
        summary="The service is experiencing request failures",
        hypotheses=[
            Hypothesis(
                statement="Widespread HTTP request failures",
                confidence="high",
                evidence_ids=["E1"],
            )
        ],
        recommended_actions=["Inspect upstream dependency health"],
        limitations=["Exact failing dependency is unknown"],
    )

    completed_state = initialize_investigation(context)

    completed_state["status"] = "completed"
    completed_state["evidence"] = [evidence]
    completed_state["report"] = report
    completed_state["tool_calls_used"] = 1

    agent = Mock(spec=InvestigationAgent)

    agent.investigate.return_value = completed_state

    service = InvestigationService(
        agent=agent,
        session_factory=factory,
        model_name="openai/gpt-oss-20b",
    )

    completed_id = service.run(incident_id)

    with session_scope(factory) as session:
        stored = session.get(
            Investigation,
            completed_id,
        )

        assert stored is not None
        assert stored.incident_id == incident_id
        assert stored.status == "completed"
        assert stored.model_name == "openai/gpt-oss-20b"
        assert stored.tool_calls_used == 1
        assert stored.error_code is None
        assert stored.error_stage is None
        assert stored.created_at.utcoffset() is not None

        assert stored.incident_context == (context.model_dump(mode="json"))

        restored_report = InvestigationReport.model_validate(stored.report)

        restored_evidence = [
            EvidenceRecord.model_validate(record) for record in stored.evidence
        ]

        assert restored_report == report
        assert restored_evidence == [evidence]

        validate_report_evidence(
            restored_report,
            restored_evidence,
        )

    print("PASS: Completed investigation persisted and reconstructed from JSONB")

    inconclusive_state = initialize_investigation(context)

    inconclusive_state["status"] = "insufficient_evidence"

    inconclusive_state["report"] = InvestigationReport(
        status="insufficient_evidence",
        summary="Unable to establish a supported hypothesis",
        hypotheses=[],
        recommended_actions=["Retrieve additional operational evidence"],
        limitations=["Operational evidence unavailable"],
    )

    agent.investigate.return_value = inconclusive_state

    inconclusive_id = service.run(incident_id)

    with session_scope(factory) as session:
        stored = session.get(
            Investigation,
            inconclusive_id,
        )

        assert stored is not None
        assert stored.status == "insufficient_evidence"
        assert stored.evidence == []
        assert stored.tool_calls_used == 0
        assert stored.report["hypotheses"] == []
        assert stored.error_code is None

    print("PASS: Inconclusive investigation persisted")

    agent.investigate.side_effect = InvestigationExecutionError(
        code="provider_error",
        stage="reason",
    )

    failed_id = service.run(incident_id)

    with session_scope(factory) as session:
        stored = session.get(
            Investigation,
            failed_id,
        )

        assert stored is not None
        assert stored.status == "failed"
        assert stored.report is None
        assert stored.evidence == []
        assert stored.tool_calls_used is None
        assert stored.error_code == "provider_error"
        assert stored.error_stage == "reason"

        assert (
            session.execute(
                text(
                    "SELECT report IS NULL FROM opspilot.investigations WHERE id = :id"
                ),
                {"id": failed_id},
            ).scalar_one()
            is True
        )

    print("PASS: Sanitized failure persisted with SQL NULL report")

    with session_scope(factory) as session:
        investigations = session.scalars(
            select(Investigation).where(Investigation.incident_id == incident_id)
        ).all()

        assert len(investigations) == 3

        assert {investigation.id for investigation in investigations} == {
            completed_id,
            inconclusive_id,
            failed_id,
        }

        assert {investigation.status for investigation in investigations} == {
            "completed",
            "insufficient_evidence",
            "failed",
        }

    print("PASS: Multiple investigation outcomes preserved independently")

    valid_values = {
        "incident_id": incident_id,
        "model_name": "openai/gpt-oss-20b",
        "incident_context": context.model_dump(mode="json"),
        "status": "completed",
        "report": report.model_dump(mode="json"),
        "evidence": [
            evidence.model_dump(mode="json"),
        ],
        "tool_calls_used": 1,
        "error_code": None,
        "error_stage": None,
    }

    invalid_cases = (
        ({"status": "running"}, "23514"),
        ({"tool_calls_used": 3}, "23514"),
        ({"tool_calls_used": -1}, "23514"),
        ({"report": None}, "23514"),
        ({"evidence": []}, "23514"),
        ({"incident_context": []}, "23514"),
        ({"report": []}, "23514"),
        ({"status": "failed"}, "23514"),
        ({"error_code": "provider_error"}, "23514"),
        ({"incident_id": uuid4()}, "23503"),
    )

    for overrides, expected_sqlstate in invalid_cases:
        with pytest.raises(DBAPIError) as error:
            with session_scope(factory) as session:
                session.add(
                    Investigation(
                        id=uuid4(),
                        **{
                            **valid_values,
                            **overrides,
                        },
                    )
                )

                session.commit()

        assert error.value.orig.sqlstate == expected_sqlstate

    print("PASS: Database rejects invalid investigation records")

    with pytest.raises(DBAPIError) as error:
        with session_scope(factory) as session:
            incident = session.get(Incident, incident_id)

            session.delete(incident)

            session.commit()

    assert error.value.orig.sqlstate == "23503"

    print("PASS: Foreign key prevents deletion of associated incident")

    with session_scope(factory) as session:
        incident = session.get(Incident, incident_id)

        assert incident.status == "resolved"

        incident.title = "Updated incident title"

        session.commit()

    with session_scope(factory) as session:
        stored = session.get(
            Investigation,
            completed_id,
        )

        assert stored.incident_context["title"] == (context.title)

        incident = session.get(Incident, incident_id)

        assert incident.title == "Updated incident title"

    print("PASS: Historical investigation context remains unchanged")

    with pytest.raises(
        RuntimeError,
        match="Simulated investigation rollback",
    ):
        with session_scope(factory) as session:
            repository = InvestigationRepository(session)

            repository.save_result(
                context=context,
                state=completed_state,
                model_name="openai/gpt-oss-20b",
            )

            session.flush()

            raise RuntimeError("Simulated investigation rollback")

    with session_scope(factory) as session:
        investigations = session.scalars(
            select(Investigation).where(Investigation.incident_id == incident_id)
        ).all()

        assert len(investigations) == 3

    print("PASS: Investigation transaction rollback verified")

    command.downgrade(
        config,
        "0002_incident_observations",
    )

    assert not inspect(migration_engine).has_table(
        "investigations",
        schema="opspilot",
    )

    with session_scope(factory) as session:
        incident = session.get(Incident, incident_id)

        assert incident is not None
        assert incident.title == "Updated incident title"
        assert incident.status == "resolved"

    command.upgrade(config, "head")

    with session_scope(factory) as session:
        assert session.scalars(select(Investigation)).all() == []

        assert (
            session.get(
                Incident,
                incident_id,
            )
            is not None
        )

    print("PASS: Migration downgrade and re-upgrade preserve incidents")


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

        command.upgrade(config, "0001_create_incidents")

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

        incident_id = uuid4()

        with app_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO opspilot.incidents "
                    "(id, title, description, service_name, severity) "
                    "VALUES (:id, :title, :description, :service, :severity)"
                ),
                {
                    "id": incident_id,
                    "title": "Elevated API error rate",
                    "description": "HTTP 500 responses exceeded threshold",
                    "service": "demo-api",
                    "severity": "high",
                },
            )

        command.upgrade(config, "head")
        command.upgrade(config, "head")

        with migration_engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT version_num FROM opspilot_migrations.alembic_version")
                ).scalar_one()
                == "0009_recovery_attempts"
            )

        factory = create_session_factory(app_engine)

        with session_scope(factory) as session:
            incident = session.get(Incident, incident_id)

            assert incident is not None
            assert incident.id == incident_id
            assert incident.title == "Elevated API error rate"
            assert incident.description == ("HTTP 500 responses exceeded threshold")
            assert incident.service_name == "demo-api"
            assert incident.severity == "high"
            assert incident.status == "open"
            assert incident.created_at is not None
            assert incident.created_at.utcoffset() is not None
            assert incident.incident_kind is None
            assert incident.first_observed_at is None
            assert incident.last_observed_at is None

        print("PASS: Legacy incident preserved during migration upgrade")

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

        _verify_incident_persistence(factory)

        with app_engine.connect() as connection:
            records_before_downgrade = connection.execute(
                text(
                    "SELECT id, title, description, "
                    "service_name, severity, status, created_at "
                    "FROM opspilot.incidents ORDER BY id"
                )
            ).all()

        assert records_before_downgrade

        command.downgrade(
            config,
            "0001_create_incidents",
        )

        columns = {
            column["name"]
            for column in inspect(migration_engine).get_columns(
                "incidents",
                schema="opspilot",
            )
        }

        assert columns == {
            "id",
            "title",
            "description",
            "service_name",
            "severity",
            "status",
            "created_at",
        }

        indexes = {
            index["name"]
            for index in inspect(migration_engine).get_indexes(
                "incidents",
                schema="opspilot",
            )
        }

        assert "uq_incidents_active_service_kind" not in indexes

        with app_engine.connect() as connection:
            assert (
                connection.execute(
                    text(
                        "SELECT id, title, description, "
                        "service_name, severity, status, created_at "
                        "FROM opspilot.incidents ORDER BY id"
                    )
                ).all()
                == records_before_downgrade
            )

        print("PASS: Migration downgrade preserves original incident fields")

        command.upgrade(config, "head")

        with app_engine.connect() as connection:
            assert (
                connection.execute(
                    text(
                        "SELECT id, title, description, "
                        "service_name, severity, status, created_at "
                        "FROM opspilot.incidents ORDER BY id"
                    )
                ).all()
                == records_before_downgrade
            )

            assert (
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM opspilot.incidents "
                        "WHERE incident_kind IS NOT NULL "
                        "OR first_observed_at IS NOT NULL "
                        "OR last_observed_at IS NOT NULL"
                    )
                ).scalar_one()
                == 0
            )

        print("PASS: Migration re-upgrade preserves original incident fields")

        _verify_investigation_persistence(
            config,
            migration_engine,
            factory,
        )

        command.downgrade(config, "base")

        assert not inspect(migration_engine).has_table(
            "incidents",
            schema="opspilot",
        )

        assert not inspect(migration_engine).has_table(
            "investigations",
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

        assert inspect(migration_engine).has_table(
            "investigations",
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
                == "0009_recovery_attempts"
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
        ).scalar_one() == "0009_recovery_attempts"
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


def test_remediation_migration_lifecycle(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
):
    settings, _ = postgres_infrastructure

    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", settings.host)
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    incident_id = uuid4()
    investigation_id = uuid4()
    observed_at = datetime.now(UTC)

    context = {
        "incident_id": str(incident_id),
        "service_name": "demo-api",
        "incident_kind": "elevated_error_rate",
        "severity": "critical",
        "title": "Remediation integration incident",
        "first_observed_at": observed_at.isoformat(),
        "last_observed_at": observed_at.isoformat(),
    }

    report = {
        "status": "completed",
        "summary": "Elevated HTTP error rate observed",
        "hypotheses": [
            {
                "statement": "Application requests are failing",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        "recommended_actions": ["Inspect operational metrics"],
        "limitations": ["Root cause remains unconfirmed"],
    }

    evidence = [
        {
            "evidence_id": "E1",
            "source": "prometheus",
            "observed_at": observed_at.isoformat(),
            "summary": "error_rate_percent=100%",
        }
    ]

    def make_action(action):
        return {
            "action": action,
            "target_service": "demo-api",
            "reason": "Investigate the observed failure",
            "evidence_ids": ["E1"],
        }

    diagnostic_plan = {
        "summary": "Inspect current operational metrics",
        "actions": [
            make_action("inspect_service_metrics"),
        ],
        "limitations": ["Historical evidence requires current verification"],
    }

    recovery_plan = {
        "summary": "Inspect and conditionally recover the sandbox",
        "actions": [
            make_action("check_service_health"),
            make_action("inspect_service_metrics"),
            make_action("reset_demo_fault"),
        ],
        "limitations": ["Recovery requires execution-time verification"],
    }

    abstention = {
        "summary": "No appropriate action identified",
        "limitations": ["Insufficient actionable evidence"],
    }

    planned_values = {
        "investigation_id": investigation_id,
        "model_name": "openai/gpt-oss-20b",
        "status": "planned",
        "plan": diagnostic_plan,
        "risk_level": "low",
        "changes_state": False,
        "requires_approval": False,
    }

    try:
        assert inspect_database(engine).has_table(
            "remediation_attempts",
            schema="opspilot",
        )

        with factory() as session:
            session.add(
                Incident(
                    id=incident_id,
                    title="Remediation integration incident",
                    description="Elevated HTTP error rate",
                    service_name="demo-api",
                    severity="critical",
                    status="open",
                    incident_kind="elevated_error_rate",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                )
            )

            session.flush()

            session.add(
                Investigation(
                    id=investigation_id,
                    incident_id=incident_id,
                    model_name="openai/gpt-oss-20b",
                    incident_context=context,
                    status="completed",
                    report=report,
                    evidence=evidence,
                    tool_calls_used=1,
                )
            )

            session.commit()

        with factory() as session:
            planned = RemediationAttempt(**planned_values)

            recovery = RemediationAttempt(
                **{
                    **planned_values,
                    "plan": recovery_plan,
                    "risk_level": "medium",
                    "changes_state": True,
                    "requires_approval": True,
                }
            )

            abstained = RemediationAttempt(
                investigation_id=investigation_id,
                model_name="openai/gpt-oss-20b",
                status="abstained",
                abstention=abstention,
            )

            failed = RemediationAttempt(
                investigation_id=investigation_id,
                model_name="openai/gpt-oss-20b",
                status="failed",
                error_code="provider_error",
            )

            session.add_all([planned, recovery, abstained, failed])

            session.commit()

            planned_id = planned.id
            recovery_id = recovery.id
            abstained_id = abstained.id
            failed_id = failed.id

        with factory() as session:
            planned = session.get(RemediationAttempt, planned_id)

            recovery = session.get(RemediationAttempt, recovery_id)

            abstained = session.get(RemediationAttempt, abstained_id)

            failed = session.get(RemediationAttempt, failed_id)

            assert planned.plan == diagnostic_plan
            assert planned.risk_level == "low"
            assert planned.changes_state is False
            assert planned.requires_approval is False
            assert planned.abstention is None
            assert planned.error_code is None
            assert planned.created_at.utcoffset() is not None

            assert recovery.plan == recovery_plan
            assert recovery.risk_level == "medium"
            assert recovery.changes_state is True
            assert recovery.requires_approval is True

            assert abstained.status == "abstained"
            assert abstained.abstention == abstention
            assert abstained.plan is None
            assert abstained.risk_level is None
            assert abstained.changes_state is None
            assert abstained.requires_approval is None
            assert abstained.error_code is None

            assert failed.status == "failed"
            assert failed.error_code == "provider_error"
            assert failed.plan is None
            assert failed.abstention is None
            assert failed.risk_level is None

        invalid_cases = [
            (
                {"status": "unknown"},
                {
                    "ck_remediation_attempts_valid_status",
                    "ck_remediation_attempts_valid_outcome",
                },
            ),
            (
                {"plan": None},
                {"ck_remediation_attempts_valid_outcome"},
            ),
            (
                {"abstention": abstention},
                {"ck_remediation_attempts_valid_outcome"},
            ),
            (
                {"error_code": "provider_error"},
                {"ck_remediation_attempts_valid_outcome"},
            ),
            (
                {"requires_approval": None},
                {"ck_remediation_attempts_valid_outcome"},
            ),
            (
                {"risk_level": "unknown"},
                {"ck_remediation_attempts_valid_risk_level"},
            ),
            (
                {"changes_state": True},
                {"ck_remediation_attempts_state_change_requires_approval"},
            ),
            (
                {"plan": []},
                {"ck_remediation_attempts_valid_json_structure"},
            ),
            (
                {"plan": JSONB.NULL},
                {"ck_remediation_attempts_valid_json_structure"},
            ),
            (
                {"status": "abstained"},
                {"ck_remediation_attempts_valid_outcome"},
            ),
            (
                {"status": "failed"},
                {"ck_remediation_attempts_valid_outcome"},
            ),
        ]

        for overrides, expected_constraints in invalid_cases:
            with pytest.raises(IntegrityError) as error:
                with factory() as session:
                    session.add(
                        RemediationAttempt(
                            **{
                                **planned_values,
                                **overrides,
                            }
                        )
                    )

                    session.commit()

            assert error.value.orig.sqlstate == "23514"

            assert error.value.orig.diag.constraint_name in expected_constraints

        with pytest.raises(IntegrityError) as error:
            with factory() as session:
                session.add(
                    RemediationAttempt(
                        **{
                            **planned_values,
                            "investigation_id": uuid4(),
                        }
                    )
                )

                session.commit()

        assert error.value.orig.sqlstate == "23503"

        with pytest.raises(IntegrityError) as error:
            with factory() as session:
                investigation = session.get(
                    Investigation,
                    investigation_id,
                )

                session.delete(investigation)
                session.commit()

        assert error.value.orig.sqlstate == "23503"

        command.downgrade(
            config,
            "0003_create_investigations",
        )

        inspector = inspect_database(engine)

        assert not inspector.has_table(
            "remediation_attempts",
            schema="opspilot",
        )

        assert inspector.has_table(
            "investigations",
            schema="opspilot",
        )

        with factory() as session:
            investigation = session.get(
                Investigation,
                investigation_id,
            )

            assert investigation is not None
            assert investigation.report == report
            assert investigation.evidence == evidence

        command.upgrade(config, "head")

        assert inspect_database(engine).has_table(
            "remediation_attempts",
            schema="opspilot",
        )

        with factory() as session:
            assert (
                session.get(
                    RemediationAttempt,
                    planned_id,
                )
                is None
            )

            assert (
                session.get(
                    Investigation,
                    investigation_id,
                )
                is not None
            )

    finally:
        engine.dispose()


def test_remediation_service_persistence(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
):
    settings, _ = postgres_infrastructure

    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", settings.host)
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    incident_id = uuid4()
    investigation_id = uuid4()
    insufficient_id = uuid4()
    observed_at = datetime.now(UTC)

    context = {
        "incident_id": str(incident_id),
        "service_name": "demo-api",
        "incident_kind": "elevated_error_rate",
        "severity": "critical",
        "title": "Remediation service integration incident",
        "first_observed_at": observed_at.isoformat(),
        "last_observed_at": observed_at.isoformat(),
        "fault_state": FaultState(
            instance_id=uuid4(),
            generation=1,
            mode="dependency_failure",
            changed_at=observed_at - timedelta(seconds=30),
        ).model_dump(mode="json"),
    }

    report = {
        "status": "completed",
        "summary": "Elevated HTTP error rate observed",
        "hypotheses": [
            {
                "statement": "Application requests are failing",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        "recommended_actions": [
            "Inspect current operational metrics",
        ],
        "limitations": [
            "Root cause remains unconfirmed",
        ],
    }

    evidence = [
        {
            "evidence_id": "E1",
            "source": "prometheus",
            "observed_at": observed_at.isoformat(),
            "summary": "error_rate_percent=100%",
        }
    ]

    def make_proposal(*actions):
        return RemediationProposal(
            summary="Investigate the observed service failure",
            actions=[
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Investigate current service conditions",
                    "evidence_ids": ["E1"],
                }
                for action in actions
            ],
            limitations=[
                "Historical evidence requires current verification",
            ],
        )

    diagnostic = make_proposal(
        "inspect_service_metrics",
    )

    recovery = make_proposal(
        "check_service_health",
        "inspect_service_metrics",
        "reset_demo_fault",
    )

    abstention = RemediationProposal(
        summary="No suitable operational action",
        actions=[],
        limitations=["Insufficient actionable evidence"],
    )

    invalid = make_proposal(
        "inspect_service_metrics",
    )

    invalid.actions[0].evidence_ids = ["E999"]

    model = Mock()

    invoke = model.with_structured_output.return_value.invoke

    invoke.side_effect = [
        diagnostic,
        recovery,
        abstention,
        invalid,
        APIError(
            "Sensitive provider failure details",
            request=httpx.Request(
                "POST",
                "https://api.groq.com",
            ),
            body=None,
        ),
    ]

    planner = RemediationPlanner(model=model)

    service = RemediationService(
        planner=planner,
        session_factory=factory,
        model_name="openai/gpt-oss-120b",
    )

    try:
        with factory() as session:
            session.add(
                Incident(
                    id=incident_id,
                    title=context["title"],
                    description="Elevated HTTP error rate",
                    service_name="demo-api",
                    severity="critical",
                    status="resolved",
                    incident_kind="elevated_error_rate",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                )
            )

            session.flush()

            session.add_all(
                [
                    Investigation(
                        id=investigation_id,
                        incident_id=incident_id,
                        model_name="openai/gpt-oss-20b",
                        incident_context=context,
                        status="completed",
                        report=report,
                        evidence=evidence,
                        tool_calls_used=1,
                    ),
                    Investigation(
                        id=insufficient_id,
                        incident_id=incident_id,
                        model_name="openai/gpt-oss-20b",
                        incident_context=context,
                        status="insufficient_evidence",
                        report={
                            "status": "insufficient_evidence",
                            "summary": "Evidence unavailable",
                            "hypotheses": [],
                            "recommended_actions": [],
                            "limitations": ["No reliable evidence available"],
                        },
                        evidence=[],
                        tool_calls_used=1,
                    ),
                ]
            )

            session.commit()

        diagnostic_id = service.run(investigation_id)
        recovery_id = service.run(investigation_id)
        abstention_id = service.run(investigation_id)
        invalid_id = service.run(investigation_id)
        provider_failure_id = service.run(investigation_id)
        insufficient_failure_id = service.run(insufficient_id)

        attempt_ids = {
            diagnostic_id,
            recovery_id,
            abstention_id,
            invalid_id,
            provider_failure_id,
            insufficient_failure_id,
        }

        assert len(attempt_ids) == 6
        assert invoke.call_count == 5

        with factory() as session:
            attempts = session.scalars(
                select(RemediationAttempt).where(
                    RemediationAttempt.investigation_id.in_(
                        [investigation_id, insufficient_id]
                    )
                )
            ).all()

            assert len(attempts) == 6
            assert {attempt.id for attempt in attempts} == attempt_ids

            stored = {attempt.id: attempt for attempt in attempts}

            for attempt in attempts:
                assert attempt.model_name == "openai/gpt-oss-120b"
                assert attempt.created_at.utcoffset() is not None

            diagnostic_attempt = stored[diagnostic_id]

            assert diagnostic_attempt.status == "planned"
            assert diagnostic_attempt.investigation_id == investigation_id
            assert diagnostic_attempt.plan == diagnostic.model_dump(mode="json")
            assert diagnostic_attempt.risk_level == "low"
            assert diagnostic_attempt.changes_state is False
            assert diagnostic_attempt.requires_approval is False
            assert diagnostic_attempt.abstention is None
            assert diagnostic_attempt.error_code is None

            recovery_attempt = stored[recovery_id]

            assert recovery_attempt.status == "planned"
            assert recovery_attempt.plan == recovery.model_dump(mode="json")
            assert recovery_attempt.risk_level == "medium"
            assert recovery_attempt.changes_state is True
            assert recovery_attempt.requires_approval is True

            abstained_attempt = stored[abstention_id]

            assert abstained_attempt.status == "abstained"
            assert abstained_attempt.abstention == {
                "summary": abstention.summary,
                "limitations": abstention.limitations,
            }
            assert abstained_attempt.plan is None
            assert abstained_attempt.risk_level is None
            assert abstained_attempt.changes_state is None
            assert abstained_attempt.requires_approval is None
            assert abstained_attempt.error_code is None

            expected_failures = {
                invalid_id: "invalid_plan",
                provider_failure_id: "provider_error",
                insufficient_failure_id: "insufficient_evidence",
            }

            for attempt_id, error_code in expected_failures.items():
                attempt = stored[attempt_id]

                assert attempt.status == "failed"
                assert attempt.error_code == error_code
                assert attempt.plan is None
                assert attempt.abstention is None
                assert attempt.risk_level is None
                assert attempt.changes_state is None
                assert attempt.requires_approval is None

            assert stored[insufficient_failure_id].investigation_id == insufficient_id

            original = session.get(
                Investigation,
                investigation_id,
            )

            assert original.status == "completed"
            assert original.report == report
            assert original.evidence == evidence

    finally:
        engine.dispose()


def test_remediation_approval_migration_lifecycle(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
):
    settings, _ = postgres_infrastructure

    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", settings.host)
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    incident_id = uuid4()
    investigation_id = uuid4()
    approved_attempt_id = uuid4()
    rejected_attempt_id = uuid4()
    pending_attempt_id = uuid4()

    approved_id = uuid4()
    rejected_id = uuid4()

    observed_at = datetime.now(UTC)

    context = {
        "incident_id": str(incident_id),
        "service_name": "demo-api",
        "incident_kind": "elevated_error_rate",
        "severity": "critical",
        "title": "Approval migration integration incident",
        "first_observed_at": observed_at.isoformat(),
        "last_observed_at": observed_at.isoformat(),
    }

    report = {
        "status": "completed",
        "summary": "Elevated HTTP error rate observed",
        "hypotheses": [
            {
                "statement": "Application requests are failing",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        "recommended_actions": [
            "Inspect current operational metrics",
        ],
        "limitations": [
            "Root cause remains unconfirmed",
        ],
    }

    evidence = [
        {
            "evidence_id": "E1",
            "source": "prometheus",
            "observed_at": observed_at.isoformat(),
            "summary": "error_rate_percent=100%",
        }
    ]

    plan = {
        "summary": "Inspect and conditionally recover the sandbox",
        "actions": [
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Investigate the observed failure",
                "evidence_ids": ["E1"],
            }
            for action in (
                "check_service_health",
                "inspect_service_metrics",
                "reset_demo_fault",
            )
        ],
        "limitations": [
            "Current service conditions require verification",
        ],
    }

    def make_approval(**overrides):
        values = {
            "id": uuid4(),
            "remediation_attempt_id": pending_attempt_id,
            "reviewer_id": "operator-integration-test",
            "decision": "approved",
            "reason": "Reviewed the sandbox recovery proposal",
            "review_fingerprint": "a" * 64,
            "fingerprint_version": 1,
        }

        values.update(overrides)

        return RemediationApproval(**values)

    def assert_insert_rejected(
        expected_sqlstate,
        **overrides,
    ):
        with factory() as session:
            with pytest.raises(DBAPIError) as caught:
                session.add(make_approval(**overrides))
                session.commit()

            assert caught.value.orig.sqlstate == expected_sqlstate

            session.rollback()

    def assert_statement_rejected(
        statement,
        expected_sqlstates,
        parameters=None,
    ):
        with factory() as session:
            with pytest.raises(DBAPIError) as caught:
                session.execute(
                    text(statement),
                    parameters or {},
                )

                session.commit()

            assert caught.value.orig.sqlstate in expected_sqlstates

            session.rollback()

    try:
        with factory() as session:
            session.add(
                Incident(
                    id=incident_id,
                    title=context["title"],
                    description="Elevated HTTP error rate",
                    service_name="demo-api",
                    severity="critical",
                    status="resolved",
                    incident_kind="elevated_error_rate",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                )
            )

            session.flush()

            session.add(
                Investigation(
                    id=investigation_id,
                    incident_id=incident_id,
                    model_name="openai/gpt-oss-20b",
                    incident_context=context,
                    status="completed",
                    report=report,
                    evidence=evidence,
                    tool_calls_used=1,
                )
            )

            session.flush()

            session.add_all(
                [
                    RemediationAttempt(
                        id=attempt_id,
                        investigation_id=investigation_id,
                        model_name="openai/gpt-oss-20b",
                        status="planned",
                        plan=plan,
                        risk_level="medium",
                        changes_state=True,
                        requires_approval=True,
                    )
                    for attempt_id in (
                        approved_attempt_id,
                        rejected_attempt_id,
                        pending_attempt_id,
                    )
                ]
            )

            session.flush()

            session.add_all(
                [
                    make_approval(
                        id=approved_id,
                        remediation_attempt_id=approved_attempt_id,
                        decision="approved",
                    ),
                    make_approval(
                        id=rejected_id,
                        remediation_attempt_id=rejected_attempt_id,
                        decision="rejected",
                        reason="Current evidence does not justify recovery",
                        review_fingerprint="b" * 64,
                    ),
                ]
            )

            session.commit()

        with factory() as session:
            approved = session.get(
                RemediationApproval,
                approved_id,
            )

            rejected = session.get(
                RemediationApproval,
                rejected_id,
            )

            assert approved is not None
            assert rejected is not None

            assert approved.decision == "approved"
            assert rejected.decision == "rejected"

            assert approved.reviewer_id == "operator-integration-test"
            assert approved.fingerprint_version == 1
            assert approved.review_fingerprint == "a" * 64
            assert rejected.review_fingerprint == "b" * 64

            assert approved.decided_at.utcoffset() is not None
            assert rejected.decided_at.utcoffset() is not None

        invalid_cases = [
            ("23514", {"decision": "pending"}),
            ("23514", {"reviewer_id": ""}),
            ("23514", {"reviewer_id": "   "}),
            ("23514", {"reason": ""}),
            ("23514", {"reason": "   "}),
            ("23514", {"review_fingerprint": "a" * 63}),
            ("23514", {"review_fingerprint": "g" * 64}),
            ("23514", {"review_fingerprint": "A" * 64}),
            ("23514", {"fingerprint_version": 0}),
            ("23514", {"fingerprint_version": 2}),
            ("23502", {"reviewer_id": None}),
            ("22001", {"reviewer_id": "a" * 256}),
            ("22001", {"reason": "a" * 501}),
            ("22001", {"review_fingerprint": "a" * 65}),
            ("23503", {"remediation_attempt_id": uuid4()}),
            (
                "23505",
                {
                    "remediation_attempt_id": approved_attempt_id,
                    "decision": "rejected",
                },
            ),
        ]

        for expected_sqlstate, overrides in invalid_cases:
            assert_insert_rejected(
                expected_sqlstate,
                **overrides,
            )

        assert_statement_rejected(
            """
            UPDATE opspilot.remediation_approvals
            SET decision = 'rejected'
            WHERE id = :approval_id
            """,
            {"55000"},
            {"approval_id": approved_id},
        )

        assert_statement_rejected(
            """
            UPDATE opspilot.remediation_approvals
            SET reason = 'Modified decision reason'
            WHERE id = :approval_id
            """,
            {"55000"},
            {"approval_id": approved_id},
        )

        assert_statement_rejected(
            """
            DELETE FROM opspilot.remediation_approvals
            WHERE id = :approval_id
            """,
            {"55000"},
            {"approval_id": approved_id},
        )

        assert_statement_rejected(
            "TRUNCATE TABLE opspilot.remediation_approvals",
            {"55000", "42501"},
        )

        assert_statement_rejected(
            """
            DELETE FROM opspilot.remediation_attempts
            WHERE id = :attempt_id
            """,
            {"23503"},
            {"attempt_id": approved_attempt_id},
        )

        with factory() as session:
            trigger_definition = session.execute(
                text(
                    """
                    SELECT pg_get_triggerdef(t.oid)
                    FROM pg_trigger AS t
                    WHERE t.tgrelid =
                        'opspilot.remediation_approvals'::regclass
                    AND t.tgname =
                        'remediation_approvals_immutable'
                    AND t.tgenabled = 'O'
                    """
                )
            ).scalar_one()

            assert "UPDATE" in trigger_definition
            assert "DELETE" in trigger_definition
            assert "TRUNCATE" in trigger_definition
            assert "FOR EACH STATEMENT" in trigger_definition

            approvals = session.scalars(
                select(RemediationApproval).where(
                    RemediationApproval.remediation_attempt_id.in_(
                        [
                            approved_attempt_id,
                            rejected_attempt_id,
                            pending_attempt_id,
                        ]
                    )
                )
            ).all()

            assert len(approvals) == 2

            approved = session.get(
                RemediationApproval,
                approved_id,
            )

            assert approved.decision == "approved"
            assert approved.reason == ("Reviewed the sandbox recovery proposal")

        command.downgrade(
            config,
            "0004_create_remediation_attempts",
        )

        with factory() as session:
            assert (
                session.execute(
                    text(
                        """
                    SELECT to_regclass(
                        'opspilot.remediation_approvals'
                    ) IS NULL
                    """
                    )
                ).scalar_one()
                is True
            )

            assert (
                session.execute(
                    text(
                        """
                    SELECT to_regprocedure(
                        'opspilot.prevent_approval_mutation()'
                    ) IS NULL
                    """
                    )
                ).scalar_one()
                is True
            )

            assert (
                session.get(
                    Investigation,
                    investigation_id,
                )
                is not None
            )

            for attempt_id in (
                approved_attempt_id,
                rejected_attempt_id,
                pending_attempt_id,
            ):
                assert (
                    session.get(
                        RemediationAttempt,
                        attempt_id,
                    )
                    is not None
                )

        command.upgrade(config, "head")

        with factory() as session:
            assert session.scalars(select(RemediationApproval)).all() == []

            assert (
                session.get(
                    RemediationAttempt,
                    approved_attempt_id,
                )
                is not None
            )

    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("first_decision", "second_decision"),
    [
        ("approved", "rejected"),
        ("rejected", "approved"),
    ],
)
def test_concurrent_remediation_approval_decisions(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
    first_decision,
    second_decision,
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    incident_id = uuid4()
    investigation_id = uuid4()
    attempt_id = uuid4()

    observed_at = datetime.now(UTC)

    context = {
        "incident_id": str(incident_id),
        "service_name": "demo-api",
        "incident_kind": "elevated_error_rate",
        "severity": "critical",
        "title": "Concurrent approval integration incident",
        "first_observed_at": observed_at.isoformat(),
        "last_observed_at": observed_at.isoformat(),
    }

    report = {
        "status": "completed",
        "summary": "Elevated HTTP error rate observed",
        "hypotheses": [
            {
                "statement": "Application requests are failing",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        "recommended_actions": [
            "Inspect current operational metrics",
        ],
        "limitations": [
            "Root cause remains unconfirmed",
        ],
    }

    evidence = [
        {
            "evidence_id": "E1",
            "source": "prometheus",
            "observed_at": observed_at.isoformat(),
            "summary": "error_rate_percent=100%",
        }
    ]

    plan = {
        "summary": "Inspect and conditionally recover the sandbox",
        "actions": [
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Investigate the observed service failure",
                "evidence_ids": ["E1"],
            }
            for action in (
                "check_service_health",
                "inspect_service_metrics",
                "reset_demo_fault",
            )
        ],
        "limitations": [
            "Current operational conditions require verification",
        ],
    }

    first_ready = Event()
    release_first = Event()

    first_pid_queue = Queue()
    second_pid_queue = Queue()

    def hold_first_transaction(
        session,
        flush_context,
        instances,
    ):
        first_ready.set()

        if not release_first.wait(timeout=20):
            raise TimeoutError("First approval transaction was not released")

    def create_first_session():
        session = factory()

        pid = session.scalar(text("SELECT pg_backend_pid()"))

        first_pid_queue.put(pid)

        event.listen(
            session,
            "before_flush",
            hold_first_transaction,
            once=True,
        )

        return session

    def create_second_session():
        session = factory()

        session.execute(text("SET LOCAL statement_timeout = '20s'"))

        pid = session.scalar(text("SELECT pg_backend_pid()"))

        second_pid_queue.put(pid)

        return session

    try:
        with factory() as session:
            session.add(
                Incident(
                    id=incident_id,
                    title=context["title"],
                    description="Elevated HTTP error rate",
                    service_name="demo-api",
                    severity="critical",
                    status="resolved",
                    incident_kind="elevated_error_rate",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                )
            )

            session.flush()

            session.add(
                Investigation(
                    id=investigation_id,
                    incident_id=incident_id,
                    model_name="openai/gpt-oss-20b",
                    incident_context=context,
                    status="completed",
                    report=report,
                    evidence=evidence,
                    tool_calls_used=1,
                )
            )

            session.flush()

            session.add(
                RemediationAttempt(
                    id=attempt_id,
                    investigation_id=investigation_id,
                    model_name="openai/gpt-oss-20b",
                    status="planned",
                    plan=plan,
                    risk_level="medium",
                    changes_state=True,
                    requires_approval=True,
                )
            )

            session.commit()

        with factory() as session:
            attempt = session.get(
                RemediationAttempt,
                attempt_id,
            )

            investigation = session.get(
                Investigation,
                investigation_id,
            )

            assert attempt is not None
            assert investigation is not None

            review_fingerprint = compute_review_fingerprint(
                attempt=attempt,
                investigation=investigation,
            )

        first_request = ApprovalRequest(
            decision=first_decision,
            reason="First operator reviewed the remediation plan",
            review_fingerprint=review_fingerprint,
        )

        second_request = ApprovalRequest(
            decision=second_decision,
            reason="Second operator reviewed the remediation plan",
            review_fingerprint=review_fingerprint,
        )

        first_service = ApprovalService(
            session_factory=create_first_session,
        )

        second_service = ApprovalService(
            session_factory=create_second_session,
        )

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(
                first_service.decide,
                attempt_id=attempt_id,
                request=first_request,
                reviewer_id="operator-first",
            )

            try:
                first_pid = first_pid_queue.get(timeout=5)

                assert first_ready.wait(timeout=5), (
                    "First transaction did not reach persistence"
                )

                second_future = executor.submit(
                    second_service.decide,
                    attempt_id=attempt_id,
                    request=second_request,
                    reviewer_id="operator-second",
                )

                second_pid = second_pid_queue.get(timeout=5)

                assert first_pid != second_pid

                blocked = False
                deadline = monotonic() + 5

                with factory() as observer:
                    while monotonic() < deadline:
                        blocked = observer.scalar(
                            text(
                                """
                                SELECT :first_pid = ANY(
                                    pg_blocking_pids(:second_pid)
                                )
                                """
                            ),
                            {
                                "first_pid": first_pid,
                                "second_pid": second_pid,
                            },
                        )

                        if blocked:
                            break

                        sleep(0.05)

                assert blocked, (
                    "Second transaction was not blocked by the first transaction"
                )

                assert not first_future.done()
                assert not second_future.done()

            finally:
                release_first.set()

            approval_id = first_future.result(timeout=10)

            with pytest.raises(
                ApprovalConflictError,
                match="already has a final decision",
            ):
                second_future.result(timeout=10)

        with factory() as session:
            approvals = session.scalars(
                select(RemediationApproval).where(
                    RemediationApproval.remediation_attempt_id == attempt_id
                )
            ).all()

            assert len(approvals) == 1

            approval = approvals[0]

            assert approval.id == approval_id
            assert approval.decision == first_decision
            assert approval.reviewer_id == "operator-first"
            assert approval.reason == first_request.reason

            assert approval.review_fingerprint == review_fingerprint

            assert approval.fingerprint_version == 1
            assert approval.decided_at.utcoffset() is not None

            attempt = session.get(
                RemediationAttempt,
                attempt_id,
            )

            investigation = session.get(
                Investigation,
                investigation_id,
            )

            assert attempt.status == "planned"
            assert attempt.plan == plan
            assert attempt.risk_level == "medium"
            assert attempt.changes_state is True
            assert attempt.requires_approval is True

            assert investigation.report == report
            assert investigation.evidence == evidence

            assert (
                compute_review_fingerprint(
                    attempt=attempt,
                    investigation=investigation,
                )
                == review_fingerprint
            )

    finally:
        release_first.set()
        engine.dispose()


@pytest.mark.parametrize(
    "modified_record",
    ["plan", "report", "evidence"],
)
def test_remediation_approval_rejects_stale_database_review(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
    modified_record,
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    incident_id = uuid4()
    investigation_id = uuid4()
    attempt_id = uuid4()

    observed_at = datetime.now(UTC)

    context = {
        "incident_id": str(incident_id),
        "service_name": "demo-api",
        "incident_kind": "elevated_error_rate",
        "severity": "critical",
        "title": "Stale review integration incident",
        "first_observed_at": observed_at.isoformat(),
        "last_observed_at": observed_at.isoformat(),
    }

    report = {
        "status": "completed",
        "summary": "Elevated HTTP error rate observed",
        "hypotheses": [
            {
                "statement": "Application requests are failing",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        "recommended_actions": [
            "Inspect current operational metrics",
        ],
        "limitations": [
            "Root cause remains unconfirmed",
        ],
    }

    evidence = [
        {
            "evidence_id": "E1",
            "source": "prometheus",
            "observed_at": observed_at.isoformat(),
            "summary": "error_rate_percent=100%",
        }
    ]

    plan = {
        "summary": "Inspect and conditionally recover the sandbox",
        "actions": [
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Investigate the observed failure",
                "evidence_ids": ["E1"],
            }
            for action in (
                "check_service_health",
                "inspect_service_metrics",
                "reset_demo_fault",
            )
        ],
        "limitations": [
            "Current service conditions require verification",
        ],
    }

    service = ApprovalService(
        session_factory=factory,
    )

    try:
        with factory() as session:
            session.add(
                Incident(
                    id=incident_id,
                    title=context["title"],
                    description="Elevated HTTP error rate",
                    service_name="demo-api",
                    severity="critical",
                    status="resolved",
                    incident_kind="elevated_error_rate",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                )
            )

            session.flush()

            session.add(
                Investigation(
                    id=investigation_id,
                    incident_id=incident_id,
                    model_name="openai/gpt-oss-20b",
                    incident_context=context,
                    status="completed",
                    report=report,
                    evidence=evidence,
                    tool_calls_used=1,
                )
            )

            session.flush()

            session.add(
                RemediationAttempt(
                    id=attempt_id,
                    investigation_id=investigation_id,
                    model_name="openai/gpt-oss-20b",
                    status="planned",
                    plan=plan,
                    risk_level="medium",
                    changes_state=True,
                    requires_approval=True,
                )
            )

            session.commit()

        with factory() as session:
            attempt = session.get(
                RemediationAttempt,
                attempt_id,
            )

            investigation = session.get(
                Investigation,
                investigation_id,
            )

            assert attempt is not None
            assert investigation is not None

            original_fingerprint = compute_review_fingerprint(
                attempt=attempt,
                investigation=investigation,
            )

        original_request = ApprovalRequest(
            decision="approved",
            reason="Reviewed the original remediation proposal",
            review_fingerprint=original_fingerprint,
        )

        with factory() as session:
            attempt = session.get(
                RemediationAttempt,
                attempt_id,
            )

            investigation = session.get(
                Investigation,
                investigation_id,
            )

            assert attempt is not None
            assert investigation is not None

            if modified_record == "plan":
                attempt.plan = {
                    **attempt.plan,
                    "summary": "Updated remediation proposal",
                }

            elif modified_record == "report":
                investigation.report = {
                    **investigation.report,
                    "summary": "Updated investigation findings",
                }

            else:
                investigation.evidence = [
                    {
                        **investigation.evidence[0],
                        "summary": "error_rate_percent=90%",
                    }
                ]

            session.commit()

        with factory() as session:
            attempt = session.get(
                RemediationAttempt,
                attempt_id,
            )

            investigation = session.get(
                Investigation,
                investigation_id,
            )

            current_fingerprint = compute_review_fingerprint(
                attempt=attempt,
                investigation=investigation,
            )

            assert current_fingerprint != original_fingerprint

        with pytest.raises(
            ApprovalConflictError,
            match="review fingerprint mismatch",
        ):
            service.decide(
                attempt_id=attempt_id,
                request=original_request,
                reviewer_id="operator-integration",
            )

        with factory() as session:
            approvals = session.scalars(
                select(RemediationApproval).where(
                    RemediationApproval.remediation_attempt_id == attempt_id
                )
            ).all()

            assert approvals == []

        fresh_request = ApprovalRequest(
            decision="rejected",
            reason="Reviewed the updated data and declined recovery",
            review_fingerprint=current_fingerprint,
        )

        approval_id = service.decide(
            attempt_id=attempt_id,
            request=fresh_request,
            reviewer_id="operator-integration",
        )

        with factory() as session:
            approvals = session.scalars(
                select(RemediationApproval).where(
                    RemediationApproval.remediation_attempt_id == attempt_id
                )
            ).all()

            assert len(approvals) == 1

            approval = approvals[0]

            assert approval.id == approval_id
            assert approval.decision == "rejected"
            assert approval.reviewer_id == "operator-integration"
            assert approval.reason == fresh_request.reason

            assert approval.review_fingerprint == current_fingerprint

            assert approval.fingerprint_version == 1
            assert approval.decided_at.utcoffset() is not None

            attempt = session.get(
                RemediationAttempt,
                attempt_id,
            )

            investigation = session.get(
                Investigation,
                investigation_id,
            )

            assert attempt.status == "planned"
            assert attempt.requires_approval is True

            assert (
                compute_review_fingerprint(
                    attempt=attempt,
                    investigation=investigation,
                )
                == current_fingerprint
            )

        with pytest.raises(
            ApprovalConflictError,
            match="already has a final decision",
        ):
            service.decide(
                attempt_id=attempt_id,
                request=fresh_request,
                reviewer_id="operator-integration",
            )

    finally:
        engine.dispose()


def test_authenticated_remediation_approval_api_workflow(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
):
    database_settings, _ = postgres_infrastructure

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_HOST",
        database_settings.host,
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PORT",
        str(database_settings.port),
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_DATABASE",
        database_settings.database,
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        postgres_migrator_password,
    )

    config = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))

    command.upgrade(config, "head")

    engine = create_database_engine(database_settings)

    factory = create_session_factory(engine)

    incident_id = uuid4()
    investigation_id = uuid4()

    observed_at = datetime.now(UTC)

    token = "a" * 43
    reviewer_id = "integration-test-operator"

    headers = {
        "Authorization": f"Bearer {token}",
    }

    context = {
        "incident_id": str(incident_id),
        "service_name": "demo-api",
        "incident_kind": "elevated_error_rate",
        "severity": "critical",
        "title": "Elevated HTTP error rate",
        "first_observed_at": observed_at.isoformat(),
        "last_observed_at": observed_at.isoformat(),
        "fault_state": FaultState(
            instance_id=uuid4(),
            generation=1,
            mode="dependency_failure",
            changed_at=observed_at - timedelta(seconds=30),
        ).model_dump(mode="json"),
    }

    report = {
        "status": "completed",
        "summary": "Elevated HTTP error rate observed",
        "hypotheses": [
            {
                "statement": "Application requests are failing",
                "confidence": "high",
                "evidence_ids": ["E1"],
            }
        ],
        "recommended_actions": [
            "Inspect current operational metrics",
        ],
        "limitations": [
            "Root cause remains unconfirmed",
        ],
    }

    evidence = [
        {
            "evidence_id": "E1",
            "source": "prometheus",
            "observed_at": observed_at.isoformat(),
            "summary": "error_rate_percent=100%",
        }
    ]

    proposal = RemediationProposal.model_validate(
        {
            "summary": "Inspect and conditionally recover the sandbox",
            "actions": [
                {
                    "action": action,
                    "target_service": "demo-api",
                    "reason": "Investigate the observed failure",
                    "evidence_ids": ["E1"],
                }
                for action in (
                    "check_service_health",
                    "inspect_service_metrics",
                    "reset_demo_fault",
                )
            ],
            "limitations": [
                "Current conditions require verification",
            ],
        }
    )

    model = Mock()

    structured_model = model.with_structured_output.return_value

    structured_model.invoke.return_value = proposal

    llm_factory = Mock(return_value=model)

    monkeypatch.setattr(
        remediation,
        "LLMSettings",
        lambda: SimpleNamespace(
            model="openai/gpt-oss-20b",
        ),
    )

    monkeypatch.setattr(
        remediation,
        "create_llm",
        llm_factory,
    )

    try:
        with session_scope(factory) as session:
            session.add(
                Incident(
                    id=incident_id,
                    title=context["title"],
                    description="Synthetic integration test incident",
                    service_name="demo-api",
                    severity="critical",
                    status="resolved",
                    incident_kind="elevated_error_rate",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                )
            )

            session.flush()

            session.add(
                Investigation(
                    id=investigation_id,
                    incident_id=incident_id,
                    model_name="openai/gpt-oss-20b",
                    status="completed",
                    incident_context=context,
                    report=report,
                    evidence=evidence,
                    tool_calls_used=1,
                    error_code=None,
                    error_stage=None,
                )
            )

            session.commit()

        application = create_app(
            settings=Settings(
                environment="testing",
                database_enabled=True,
                redis_enabled=False,
            ),
            database_settings=database_settings,
        )

        application.dependency_overrides[get_operator_settings] = lambda: (
            OperatorSettings(
                token=token,
                reviewer_id=reviewer_id,
                _env_file=None,
            )
        )

        creation_path = f"/investigations/{investigation_id}/remediation-attempts"

        with TestClient(application) as client:
            response = client.post(creation_path)

            assert response.status_code == 401

            llm_factory.assert_not_called()
            structured_model.invoke.assert_not_called()

            response = client.get(
                f"/incidents/{incident_id}",
                headers=headers,
            )

            assert response.status_code == 200
            assert response.json()["id"] == str(incident_id)

            response = client.get(
                "/incidents",
                headers=headers,
                params={
                    "status": "resolved",
                    "limit": 100,
                },
            )

            assert response.status_code == 200

            assert str(incident_id) in {item["id"] for item in response.json()["items"]}

            response = client.get(
                f"/investigations/{investigation_id}",
                headers=headers,
            )

            assert response.status_code == 200
            assert response.json()["report"] == report
            assert response.json()["evidence"] == evidence

            response = client.post(
                creation_path,
                headers=headers,
            )

            assert response.status_code == 201

            first_attempt_id = UUID(response.json()["attempt_id"])

            first_attempt_path = f"/remediation-attempts/{first_attempt_id}"

            assert response.headers["location"] == first_attempt_path

            response = client.get(
                first_attempt_path,
                headers=headers,
            )

            assert response.status_code == 200

            attempt_data = response.json()

            assert attempt_data["status"] == "planned"
            assert attempt_data["risk_level"] == "medium"
            assert attempt_data["changes_state"] is True
            assert attempt_data["requires_approval"] is True

            response = client.get(
                f"{first_attempt_path}/review",
                headers=headers,
            )

            assert response.status_code == 200

            first_review = response.json()

            assert first_review["attempt"] == attempt_data
            assert first_review["investigation"]["report"] == report
            assert first_review["investigation"]["evidence"] == evidence

            assert first_review["approval"] is None

            assert first_review["approval_matches_current_review"] is None

            assert response.headers["cache-control"] == "no-store"

            first_payload = {
                "decision": "approved",
                "reason": "Approved for synthetic sandbox testing",
                "review_fingerprint": first_review["review_fingerprint"],
            }

            response = client.post(
                f"{first_attempt_path}/approval",
                headers=headers,
                json=first_payload,
            )

            assert response.status_code == 201

            first_approval_id = UUID(response.json()["approval_id"])

            response = client.get(
                f"{first_attempt_path}/review",
                headers=headers,
            )

            assert response.status_code == 200

            approved_review = response.json()

            assert approved_review["approval"]["id"] == str(first_approval_id)

            assert approved_review["approval"]["decision"] == "approved"

            assert approved_review["approval"]["reviewer_id"] == reviewer_id

            assert approved_review["approval_matches_current_review"] is True

            response = client.post(
                f"{first_attempt_path}/approval",
                headers=headers,
                json={
                    **first_payload,
                    "decision": "rejected",
                },
            )

            assert response.status_code == 409

            assert response.json() == {
                "detail": "Remediation approval conflict",
            }

            response = client.post(
                creation_path,
                headers=headers,
            )

            assert response.status_code == 201

            second_attempt_id = UUID(response.json()["attempt_id"])

            assert second_attempt_id != first_attempt_id

            second_attempt_path = f"/remediation-attempts/{second_attempt_id}"

            response = client.get(
                f"{second_attempt_path}/review",
                headers=headers,
            )

            assert response.status_code == 200

            old_fingerprint = response.json()["review_fingerprint"]

            with session_scope(factory) as session:
                attempt = session.get(
                    RemediationAttempt,
                    second_attempt_id,
                )

                assert attempt is not None

                attempt.plan = {
                    **attempt.plan,
                    "summary": "Updated synthetic recovery proposal",
                }

                session.commit()

            response = client.post(
                f"{second_attempt_path}/approval",
                headers=headers,
                json={
                    "decision": "approved",
                    "reason": "Approval of outdated review",
                    "review_fingerprint": old_fingerprint,
                },
            )

            assert response.status_code == 409

            assert response.json() == {
                "detail": "Remediation approval conflict",
            }

            response = client.get(
                f"{second_attempt_path}/review",
                headers=headers,
            )

            assert response.status_code == 200

            fresh_review = response.json()

            assert fresh_review["review_fingerprint"] != old_fingerprint

            assert fresh_review["approval"] is None

            response = client.post(
                f"{second_attempt_path}/approval",
                headers=headers,
                json={
                    "decision": "rejected",
                    "reason": "Updated proposal requires further investigation",
                    "review_fingerprint": fresh_review["review_fingerprint"],
                },
            )

            assert response.status_code == 201

            second_approval_id = UUID(response.json()["approval_id"])

            response = client.get(
                f"{second_attempt_path}/review",
                headers=headers,
            )

            assert response.status_code == 200

            rejected_review = response.json()

            assert rejected_review["approval"]["decision"] == "rejected"

            assert rejected_review["approval_matches_current_review"] is True

        assert llm_factory.call_count == 2
        assert structured_model.invoke.call_count == 2

        with session_scope(factory) as session:
            decisions = session.scalars(
                select(RemediationApproval).where(
                    RemediationApproval.remediation_attempt_id.in_(
                        [
                            first_attempt_id,
                            second_attempt_id,
                        ]
                    )
                )
            ).all()

            assert len(decisions) == 2

            decisions_by_id = {decision.id: decision for decision in decisions}

            assert decisions_by_id[first_approval_id].decision == "approved"

            assert decisions_by_id[second_approval_id].decision == "rejected"

            assert all(decision.reviewer_id == reviewer_id for decision in decisions)

            for attempt_id in (
                first_attempt_id,
                second_attempt_id,
            ):
                attempt = session.get(
                    RemediationAttempt,
                    attempt_id,
                )

                assert attempt is not None
                assert attempt.status == "planned"
                assert attempt.requires_approval is True

            investigation = session.get(
                Investigation,
                investigation_id,
            )

            assert investigation is not None
            assert investigation.report == report
            assert investigation.evidence == evidence
            assert investigation.incident_context == context

    finally:
        engine.dispose()


def test_remediation_execution_migration_lifecycle(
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    table = RemediationExecution.__table__

    columns = {
        column["name"]: column
        for column in inspect(engine).get_columns(
            "remediation_executions",
            schema="opspilot",
        )
    }

    assert "acknowledgement_received_at" in columns

    acknowledgement_column = columns["acknowledgement_received_at"]

    assert acknowledgement_column["nullable"] is True

    assert acknowledgement_column["type"].timezone is True

    assert acknowledgement_column["default"] is None

    observed_at = datetime.now(UTC)
    started_at = observed_at + timedelta(seconds=1)
    finished_at = observed_at + timedelta(seconds=2)

    incident_id = uuid4()
    investigation_id = uuid4()

    try:
        with session_scope(factory) as session:
            incident = Incident(
                id=incident_id,
                title="Synthetic execution incident",
                description="Execution migration verification",
                service_name="demo-api",
                severity="critical",
                status="resolved",
                incident_kind="elevated_error_rate",
                first_observed_at=observed_at,
                last_observed_at=observed_at,
            )

            session.add(incident)
            session.flush()

            investigation = Investigation(
                id=investigation_id,
                incident_id=incident_id,
                model_name="openai/gpt-oss-20b",
                status="completed",
                incident_context={
                    "incident_id": str(incident_id),
                    "service_name": "demo-api",
                    "incident_kind": "elevated_error_rate",
                    "severity": "critical",
                    "title": incident.title,
                    "first_observed_at": observed_at.isoformat(),
                    "last_observed_at": observed_at.isoformat(),
                },
                report={
                    "status": "completed",
                    "summary": "Synthetic operational failure",
                    "hypotheses": [
                        {
                            "statement": "Requests are failing",
                            "confidence": "high",
                            "evidence_ids": ["E1"],
                        }
                    ],
                    "recommended_actions": [
                        "Inspect operational metrics",
                    ],
                    "limitations": [
                        "Root cause remains unconfirmed",
                    ],
                },
                evidence=[
                    {
                        "evidence_id": "E1",
                        "source": "prometheus",
                        "observed_at": observed_at.isoformat(),
                        "summary": "error_rate_percent=100%",
                    }
                ],
                tool_calls_used=1,
                error_code=None,
                error_stage=None,
            )

            session.add(investigation)
            session.flush()

            def make_reservation(*, changes_state=False):
                actions = [
                    "check_service_health",
                    "inspect_service_metrics",
                ]

                if changes_state:
                    actions.append("reset_demo_fault")

                plan = {
                    "summary": "Synthetic execution proposal",
                    "actions": [
                        {
                            "action": action,
                            "target_service": "demo-api",
                            "reason": "Inspect synthetic failure",
                            "evidence_ids": ["E1"],
                        }
                        for action in actions
                    ],
                    "limitations": [
                        "Sandbox verification only",
                    ],
                }

                attempt = RemediationAttempt(
                    id=uuid4(),
                    investigation_id=investigation_id,
                    model_name="openai/gpt-oss-20b",
                    status="planned",
                    plan=plan,
                    abstention=None,
                    risk_level=("medium" if changes_state else "low"),
                    changes_state=changes_state,
                    requires_approval=changes_state,
                    error_code=None,
                )

                session.add(attempt)
                session.flush()

                fingerprint = compute_review_fingerprint(
                    attempt=attempt,
                    investigation=investigation,
                )

                approval_id = None

                if changes_state:
                    approval_id = uuid4()

                    session.add(
                        RemediationApproval(
                            id=approval_id,
                            remediation_attempt_id=attempt.id,
                            reviewer_id="integration-reviewer",
                            decision="approved",
                            reason="Synthetic sandbox approval",
                            review_fingerprint=fingerprint,
                            fingerprint_version=1,
                        )
                    )

                    session.flush()

                return {
                    "id": uuid4(),
                    "remediation_attempt_id": attempt.id,
                    "approval_id": approval_id,
                    "operator_id": "integration-operator",
                    "review_fingerprint": fingerprint,
                    "fingerprint_version": 1,
                    "plan_snapshot": plan,
                    "changes_state": changes_state,
                    "requires_approval": changes_state,
                    "created_at": observed_at,
                }

            def assert_rejected(statement, *sqlstates):
                with pytest.raises(DBAPIError) as captured:
                    with session.begin_nested():
                        session.execute(statement)

                assert captured.value.orig.sqlstate in sqlstates

            def insert_execution(values):
                session.execute(table.insert().values(**values))

            def update_execution(execution_id, **values):
                return table.update().where(table.c.id == execution_id).values(**values)

            def load_execution(execution_id):
                return (
                    session.execute(select(table).where(table.c.id == execution_id))
                    .mappings()
                    .one()
                )

            reservation = make_reservation()
            execution_id = reservation["id"]

            approved_reservation = make_reservation(
                changes_state=True,
            )

            invalid_insert_cases = [
                ({"status": "running"}, "55000"),
                ({"status": "succeeded"}, "55000"),
                ({"status": "unknown"}, "55000"),
                ({"operator_id": "   "}, "23514"),
                ({"operator_id": None}, "23502"),
                ({"review_fingerprint": "invalid"}, "23514"),
                ({"review_fingerprint": "A" * 64}, "23514"),
                ({"fingerprint_version": 2}, "23514"),
                ({"plan_snapshot": []}, "23514"),
                ({"action_results": {}}, "23514"),
                ({"action_results": [{"unexpected": True}]}, "23514"),
                ({"verification_result": {}}, "23514"),
                ({"changes_state": True}, "23514"),
                ({"requires_approval": True}, "23514"),
                ({"started_at": started_at}, "23514"),
                ({"finished_at": finished_at}, "23514"),
                ({"error_code": "unexpected"}, "23514"),
                (
                    {"remediation_attempt_id": uuid4()},
                    "23503",
                ),
                ({"status": "pending_recovery"}, "55000"),
                (
                    {
                        "acknowledgement_received_at": started_at,
                    },
                    "23514",
                ),
            ]

            for overrides, sqlstate in invalid_insert_cases:
                assert_rejected(
                    table.insert().values(
                        **{
                            **reservation,
                            **overrides,
                        }
                    ),
                    sqlstate,
                )

            assert_rejected(
                table.insert().values(
                    **{
                        **approved_reservation,
                        "approval_id": uuid4(),
                    }
                ),
                "23503",
            )

            insert_execution(reservation)
            insert_execution(approved_reservation)

            pending = load_execution(execution_id)

            assert pending["status"] == "pending"
            assert pending["action_results"] == []
            assert pending["verification_result"] is None
            assert pending["started_at"] is None
            assert pending["finished_at"] is None

            assert_rejected(
                table.insert().values(
                    **{
                        **reservation,
                        "id": uuid4(),
                    }
                ),
                "23505",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    status="succeeded",
                    started_at=started_at,
                    finished_at=finished_at,
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    status="running",
                    started_at=started_at,
                    action_results=[{"unexpected": True}],
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    status="running",
                    started_at=started_at,
                    operator_id="another-operator",
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    status="running",
                    started_at=started_at,
                    plan_snapshot={
                        **reservation["plan_snapshot"],
                        "summary": "Modified reserved plan",
                    },
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    status="running",
                    started_at=observed_at - timedelta(seconds=1),
                ),
                "23514",
            )

            session.execute(
                update_execution(
                    execution_id,
                    status="running",
                    started_at=started_at,
                )
            )

            running = load_execution(execution_id)

            assert running["status"] == "running"
            assert running["started_at"] == started_at

            assert_rejected(
                update_execution(
                    execution_id,
                    status="pending",
                    started_at=None,
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    started_at=finished_at,
                ),
                "55000",
            )

            first_result = {
                "action": "check_service_health",
                "status": "succeeded",
            }

            second_result = {
                "action": "inspect_service_metrics",
                "status": "succeeded",
            }

            session.execute(
                update_execution(
                    execution_id,
                    action_results=[first_result],
                )
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    action_results=[],
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    action_results=[
                        {
                            **first_result,
                            "status": "failed",
                        }
                    ],
                ),
                "55000",
            )

            session.execute(
                update_execution(
                    execution_id,
                    action_results=[
                        first_result,
                        second_result,
                    ],
                )
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    action_results=[
                        second_result,
                        first_result,
                    ],
                ),
                "55000",
            )

            verification = {
                "status": "verified",
            }

            session.execute(
                update_execution(
                    execution_id,
                    verification_result=verification,
                )
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    verification_result=None,
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    verification_result={
                        "status": "modified",
                    },
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    status="succeeded",
                    finished_at=observed_at,
                ),
                "23514",
            )

            session.execute(
                update_execution(
                    execution_id,
                    status="succeeded",
                    finished_at=finished_at,
                )
            )

            completed = load_execution(execution_id)

            assert completed["status"] == "succeeded"

            assert completed["action_results"] == [
                first_result,
                second_result,
            ]

            assert completed["verification_result"] == verification

            assert completed["plan_snapshot"] == reservation["plan_snapshot"]

            assert_rejected(
                update_execution(
                    execution_id,
                    status="running",
                    finished_at=None,
                ),
                "55000",
            )

            assert_rejected(
                update_execution(
                    execution_id,
                    action_results=[
                        first_result,
                        second_result,
                        {"unexpected": True},
                    ],
                ),
                "55000",
            )

            approved_execution_id = approved_reservation["id"]

            assert_rejected(
                update_execution(
                    approved_execution_id,
                    status="blocked",
                    started_at=started_at,
                    finished_at=finished_at,
                    error_code="safety_gate_blocked",
                ),
                "55000",
            )

            session.execute(
                update_execution(
                    approved_execution_id,
                    status="blocked",
                    finished_at=finished_at,
                    error_code="safety_gate_blocked",
                )
            )

            blocked = load_execution(approved_execution_id)

            assert blocked["status"] == "blocked"
            assert blocked["started_at"] is None
            assert blocked["action_results"] == []

            for terminal_status in (
                "failed",
                "blocked",
                "indeterminate",
            ):
                values = make_reservation()

                terminal_id = values["id"]

                insert_execution(values)

                session.execute(
                    update_execution(
                        terminal_id,
                        status="running",
                        started_at=started_at,
                    )
                )

                assert_rejected(
                    update_execution(
                        terminal_id,
                        status=terminal_status,
                        finished_at=finished_at,
                    ),
                    "23514",
                )

                session.execute(
                    update_execution(
                        terminal_id,
                        status=terminal_status,
                        finished_at=finished_at,
                        error_code="synthetic_execution_error",
                    )
                )

                terminal = load_execution(terminal_id)

                assert terminal["status"] == terminal_status

                assert terminal["error_code"] == ("synthetic_execution_error")

                assert_rejected(
                    update_execution(
                        terminal_id,
                        status="running",
                        finished_at=None,
                        error_code=None,
                    ),
                    "55000",
                )

            with session.begin_nested() as recovery_scope:
                recovery_reservation = make_reservation(
                    changes_state=True,
                )

                recovery_id = recovery_reservation["id"]

                insert_execution(recovery_reservation)

                session.execute(
                    update_execution(
                        recovery_id,
                        status="running",
                        started_at=started_at,
                    )
                )

                diagnostic_results = [
                    {
                        "action": "check_service_health",
                        "status": "succeeded",
                        "details": {
                            "service_name": "demo-api",
                            "health_endpoint_ok": True,
                        },
                    },
                    {
                        "action": "inspect_service_metrics",
                        "status": "succeeded",
                        "details": {
                            "service_name": "demo-api",
                            "collection_status": "available",
                        },
                    },
                ]

                for index, result in enumerate(diagnostic_results):
                    ExecutionRepository(session).record_action_result(
                        recovery_id,
                        action_index=index,
                        result=result,
                    )

                fault = FaultState(
                    instance_id=uuid4(),
                    generation=7,
                    mode="dependency_failure",
                    changed_at=(observed_at - timedelta(minutes=2)),
                )

                evaluated_at = started_at + timedelta(seconds=1)

                intended_at = evaluated_at + timedelta(seconds=1)

                received_at = intended_at + timedelta(seconds=1)

                acknowledged_fault = fault.model_copy(
                    update={
                        "generation": 8,
                        "mode": "normal",
                        "changed_at": received_at,
                    },
                )

                reset_result = {
                    "action": "reset_demo_fault",
                    "status": "succeeded",
                    "details": {
                        "service_name": "demo-api",
                        "before": fault.model_dump(mode="json"),
                        "after": acknowledged_fault.model_dump(
                            mode="json",
                        ),
                    },
                }

                completed_results = [
                    *diagnostic_results,
                    reset_result,
                ]

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="pending_recovery",
                        action_results=completed_results,
                        acknowledgement_received_at=received_at,
                    ),
                    "55000",
                    "23514",
                )

                evidence = ResetEvidence(
                    fault=fault,
                    evaluation_time=evaluated_at,
                    scraped_at=(evaluated_at - timedelta(seconds=5)),
                    target_instance="demo-api:8000",
                    minimum_sample_count=12,
                    availability=1.0,
                    request_rate=5.0,
                    error_rate_percent=100.0,
                    p95_latency_seconds=0.12,
                )

                ResetIntentRepository(session).record_intent(
                    recovery_id,
                    evidence=evidence,
                    intended_at=intended_at,
                )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="pending_recovery",
                        action_results=completed_results,
                    ),
                    "55000",
                    "23514",
                )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="pending_recovery",
                        acknowledgement_received_at=received_at,
                    ),
                    "55000",
                    "23514",
                )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="pending_recovery",
                        action_results=completed_results,
                        acknowledgement_received_at=(
                            intended_at - timedelta(seconds=1)
                        ),
                    ),
                    "55000",
                    "23514",
                )

                invalid_acknowledgements = [
                    {"instance_id": str(uuid4())},
                    {"generation": 9},
                    {"mode": "high_latency"},
                ]

                for overrides in invalid_acknowledgements:
                    invalid_result = {
                        **reset_result,
                        "details": {
                            **reset_result["details"],
                            "after": {
                                **reset_result["details"]["after"],
                                **overrides,
                            },
                        },
                    }

                    assert_rejected(
                        update_execution(
                            recovery_id,
                            status="pending_recovery",
                            action_results=[
                                *diagnostic_results,
                                invalid_result,
                            ],
                            acknowledgement_received_at=received_at,
                        ),
                        "55000",
                        "23514",
                    )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="succeeded",
                        action_results=completed_results,
                        finished_at=received_at,
                        verification_result={
                            "status": "verified",
                        },
                    ),
                    "55000",
                    "23514",
                )

                recovery_count_before = dashboard.get_dashboard_summary(
                    response=Response(),
                    session=session,
                ).active_recoveries

                session.execute(
                    update_execution(
                        recovery_id,
                        status="pending_recovery",
                        action_results=completed_results,
                        acknowledgement_received_at=received_at,
                    )
                )

                pending_recovery = load_execution(recovery_id)

                assert (
                    dashboard.get_dashboard_summary(
                        response=Response(),
                        session=session,
                    ).active_recoveries
                    == recovery_count_before + 1
                )

                assert pending_recovery["status"] == "pending_recovery"

                assert pending_recovery["acknowledgement_received_at"] == received_at

                assert pending_recovery["action_results"] == completed_results

                assert pending_recovery["finished_at"] is None

                assert pending_recovery["verification_result"] is None

                assert pending_recovery["error_code"] is None

                assert_rejected(
                    update_execution(
                        recovery_id,
                        acknowledgement_received_at=None,
                    ),
                    "55000",
                    "23514",
                )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        acknowledgement_received_at=(
                            received_at + timedelta(seconds=1)
                        ),
                    ),
                    "55000",
                    "23514",
                )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="running",
                    ),
                    "55000",
                )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        action_results=[
                            *completed_results,
                            reset_result,
                        ],
                    ),
                    "55000",
                    "23514",
                )

                recovery_finished_at = received_at + timedelta(seconds=80)

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="succeeded",
                        finished_at=recovery_finished_at,
                    ),
                    "55000",
                    "23514",
                )

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="succeeded",
                        finished_at=(received_at + timedelta(seconds=1)),
                        verification_result={
                            "status": "verified",
                        },
                    ),
                    "55000",
                    "23514",
                )

                verification_result = {
                    "status": "verified",
                    "evidence": {
                        "fault": acknowledged_fault.model_dump(
                            mode="json",
                        ),
                        "evaluation_time": (
                            recovery_finished_at - timedelta(seconds=1)
                        ).isoformat(),
                        "scraped_at": (
                            recovery_finished_at - timedelta(seconds=5)
                        ).isoformat(),
                        "target_instance": "demo-api:8000",
                        "minimum_sample_count": 12,
                        "health_endpoint_ok": True,
                        "availability": 1.0,
                        "request_rate": 5.0,
                        "error_rate_percent": 0.0,
                        "p95_latency_seconds": 0.12,
                    },
                }

                with session.begin_nested() as success_scope:
                    invalid_verification_results = [
                        {
                            "status": "verified",
                        },
                        {
                            **verification_result,
                            "status": "unverified",
                        },
                        {
                            **verification_result,
                            "evidence": {
                                **verification_result["evidence"],
                                "fault": {
                                    **verification_result["evidence"]["fault"],
                                    "generation": 9,
                                },
                            },
                        },
                    ]

                    for invalid_result in invalid_verification_results:
                        assert_rejected(
                            update_execution(
                                recovery_id,
                                status="succeeded",
                                finished_at=recovery_finished_at,
                                verification_result=invalid_result,
                            ),
                            "55000",
                            "23514",
                        )

                    session.execute(
                        update_execution(
                            recovery_id,
                            status="succeeded",
                            finished_at=recovery_finished_at,
                            verification_result=verification_result,
                        )
                    )

                    successful_recovery = load_execution(
                        recovery_id,
                    )

                    assert successful_recovery["status"] == "succeeded"

                    assert successful_recovery["finished_at"] == recovery_finished_at

                    assert (
                        successful_recovery["acknowledgement_received_at"]
                        == received_at
                    )

                    assert (
                        successful_recovery["verification_result"]
                        == verification_result
                    )

                    assert successful_recovery["action_results"] == completed_results

                    assert successful_recovery["error_code"] is None

                    assert_rejected(
                        update_execution(
                            recovery_id,
                            verification_result={
                                "status": "modified",
                            },
                        ),
                        "55000",
                    )

                    assert_rejected(
                        update_execution(
                            recovery_id,
                            status="pending_recovery",
                            finished_at=None,
                        ),
                        "55000",
                    )

                    success_scope.rollback()

                assert load_execution(recovery_id)["status"] == "pending_recovery"

                recovery_migration = import_module(
                    "migrations.versions.0008_execution_recovery"
                )

                def assert_recovery_downgrade_rejected():
                    with pytest.raises(DBAPIError) as captured:
                        with session.begin_nested():
                            migration_context = MigrationContext.configure(
                                connection=session.connection(),
                            )

                            with Operations.context(
                                migration_context,
                            ):
                                recovery_migration.downgrade()

                    assert captured.value.orig.sqlstate == "55000"

                    assert (
                        "Cannot discard persisted recovery acknowledgement records"
                    ) in str(captured.value.orig)

                assert_recovery_downgrade_rejected()

                assert load_execution(recovery_id)["status"] == "pending_recovery"

                session.execute(
                    update_execution(
                        recovery_id,
                        status="indeterminate",
                        finished_at=recovery_finished_at,
                        error_code="recovery_unverified",
                    )
                )

                terminal_recovery = load_execution(recovery_id)

                assert (
                    dashboard.get_dashboard_summary(
                        response=Response(),
                        session=session,
                    ).active_recoveries
                    == recovery_count_before
                )

                assert terminal_recovery["status"] == "indeterminate"

                assert terminal_recovery["acknowledgement_received_at"] == received_at

                assert terminal_recovery["action_results"] == completed_results

                assert_rejected(
                    update_execution(
                        recovery_id,
                        status="pending_recovery",
                        finished_at=None,
                        error_code=None,
                    ),
                    "55000",
                )

                assert_recovery_downgrade_rejected()

                assert load_execution(recovery_id)["status"] == "indeterminate"

                recovery_scope.rollback()

            assert_rejected(
                table.delete().where(table.c.id == execution_id),
                "55000",
            )

            assert_rejected(
                text("TRUNCATE TABLE opspilot.remediation_executions"),
                "55000",
                "42501",
            )

            session.commit()

        with session_scope(factory) as session:
            persisted = session.get(
                RemediationExecution,
                execution_id,
            )

            assert persisted is not None
            assert persisted.status == "succeeded"

            assert persisted.action_results == [
                first_result,
                second_result,
            ]

            assert persisted.verification_result == verification

            persisted_approval = session.get(
                RemediationApproval,
                approved_reservation["approval_id"],
            )

            assert persisted_approval is not None
            assert persisted_approval.decision == "approved"

        command.downgrade(
            config,
            "0005_remediation_approvals",
        )

        with session_scope(factory) as session:
            assert (
                session.execute(
                    text("SELECT to_regclass('opspilot.remediation_executions')")
                ).scalar_one()
                is None
            )

            assert (
                session.get(
                    Incident,
                    incident_id,
                )
                is not None
            )

            assert (
                session.get(
                    Investigation,
                    investigation_id,
                )
                is not None
            )

            assert (
                session.get(
                    RemediationAttempt,
                    reservation["remediation_attempt_id"],
                )
                is not None
            )

            assert (
                session.get(
                    RemediationApproval,
                    approved_reservation["approval_id"],
                )
                is not None
            )

        command.upgrade(config, "head")

        with session_scope(factory) as session:
            assert session.execute(select(table.c.id)).all() == []

            trigger_names = set(
                session.execute(
                    text(
                        "SELECT tgname "
                        "FROM pg_trigger "
                        "WHERE tgrelid = "
                        "'opspilot.remediation_executions'::regclass "
                        "AND NOT tgisinternal "
                        "AND tgenabled = 'O'"
                    )
                )
                .scalars()
                .all()
            )

            assert {
                "remediation_executions_lifecycle",
                "remediation_executions_no_removal",
            }.issubset(trigger_names)

    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "operation",
    ["reserve", "claim"],
)
@pytest.mark.parametrize(
    "first_commits",
    [True, False],
)
def test_concurrent_execution_repository_operations(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
    operation,
    first_commits,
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)

    factory = create_session_factory(engine)

    incident_id = uuid4()
    investigation_id = uuid4()
    attempt_id = uuid4()

    observed_at = datetime.now(UTC)

    plan = {
        "summary": "Inspect synthetic sandbox failure",
        "actions": [
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Inspect operational evidence",
                "evidence_ids": ["E1"],
            }
            for action in (
                "check_service_health",
                "inspect_service_metrics",
            )
        ],
        "limitations": [
            "Synthetic concurrency verification",
        ],
    }

    first_ready = Event()
    second_ready = Event()
    release_first = Event()

    backend_pids = {}

    try:
        with session_scope(factory) as session:
            incident = Incident(
                id=incident_id,
                title="Synthetic concurrency incident",
                description="Execution reservation verification",
                service_name="demo-api",
                severity="critical",
                status="resolved",
                incident_kind="elevated_error_rate",
                first_observed_at=observed_at,
                last_observed_at=observed_at,
            )

            session.add(incident)
            session.flush()

            investigation = Investigation(
                id=investigation_id,
                incident_id=incident_id,
                model_name="openai/gpt-oss-20b",
                status="completed",
                incident_context={
                    "incident_id": str(incident_id),
                    "service_name": "demo-api",
                    "incident_kind": "elevated_error_rate",
                    "severity": "critical",
                    "title": incident.title,
                    "first_observed_at": observed_at.isoformat(),
                    "last_observed_at": observed_at.isoformat(),
                },
                report={
                    "status": "completed",
                    "summary": "Synthetic operational failure",
                    "hypotheses": [
                        {
                            "statement": "Requests are failing",
                            "confidence": "high",
                            "evidence_ids": ["E1"],
                        }
                    ],
                    "recommended_actions": [
                        "Inspect operational metrics",
                    ],
                    "limitations": [
                        "Root cause remains unconfirmed",
                    ],
                },
                evidence=[
                    {
                        "evidence_id": "E1",
                        "source": "prometheus",
                        "observed_at": observed_at.isoformat(),
                        "summary": "error_rate_percent=100%",
                    }
                ],
                tool_calls_used=1,
                error_code=None,
                error_stage=None,
            )

            session.add(investigation)
            session.flush()

            attempt = RemediationAttempt(
                id=attempt_id,
                investigation_id=investigation_id,
                model_name="openai/gpt-oss-20b",
                status="planned",
                plan=plan,
                abstention=None,
                risk_level="low",
                changes_state=False,
                requires_approval=False,
                error_code=None,
            )

            session.add(attempt)
            session.flush()

            fingerprint = compute_review_fingerprint(
                attempt=attempt,
                investigation=investigation,
            )

            reserved_execution_id = None
            first_started_at = observed_at

            if operation == "claim":
                reserved_execution_id = ExecutionRepository(session).reserve(
                    attempt=attempt,
                    approval_id=None,
                    operator_id="concurrency-operator",
                    review_fingerprint=fingerprint,
                )

                execution = session.get(
                    RemediationExecution,
                    reserved_execution_id,
                )

                assert execution is not None

                first_started_at = execution.created_at + timedelta(seconds=1)

            second_started_at = first_started_at + timedelta(seconds=1)

            session.commit()

        def perform_operation(session, started_at):
            repository = ExecutionRepository(session)

            if operation == "reserve":
                attempt = session.get(
                    RemediationAttempt,
                    attempt_id,
                )

                assert attempt is not None

                return repository.reserve(
                    attempt=attempt,
                    approval_id=None,
                    operator_id="concurrency-operator",
                    review_fingerprint=fingerprint,
                )

            execution = repository.claim(
                reserved_execution_id,
                started_at=started_at,
            )

            return execution.id

        def first_worker():
            with session_scope(factory) as session:
                backend_pids["first"] = session.scalar(text("SELECT pg_backend_pid()"))

                execution_id = perform_operation(
                    session,
                    first_started_at,
                )

                first_ready.set()

                assert release_first.wait(timeout=25)

                if first_commits:
                    session.commit()

                else:
                    session.rollback()

                return execution_id

        def second_worker():
            with session_scope(factory) as session:
                session.execute(text("SET LOCAL statement_timeout = '20s'"))

                backend_pids["second"] = session.scalar(text("SELECT pg_backend_pid()"))

                second_ready.set()

                try:
                    execution_id = perform_operation(
                        session,
                        second_started_at,
                    )

                except ExecutionConflictError as error:
                    assert session.scalar(text("SELECT 1")) == 1

                    return ("conflict", str(error))

                session.commit()

                return ("succeeded", execution_id)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(first_worker)

            try:
                assert first_ready.wait(timeout=10)

                second_future = executor.submit(second_worker)

                assert second_ready.wait(timeout=10)

                assert backend_pids["first"] != backend_pids["second"]

                blocked = False

                deadline = monotonic() + 8

                with session_scope(factory) as observer:
                    while monotonic() < deadline:
                        blocked = observer.scalar(
                            text(
                                "SELECT :first_pid = ANY(pg_blocking_pids(:second_pid))"
                            ),
                            {
                                "first_pid": backend_pids["first"],
                                "second_pid": backend_pids["second"],
                            },
                        )

                        if blocked:
                            break

                        sleep(0.05)

                assert blocked, (
                    "Second transaction never blocked on the first transaction"
                )

                assert not second_future.done()

            finally:
                release_first.set()

            first_result = first_future.result(timeout=25)

            second_outcome, second_result = second_future.result(timeout=25)

        if first_commits:
            assert second_outcome == "conflict"

            expected_error = (
                "Remediation attempt already has an execution"
                if operation == "reserve"
                else "Execution is not pending"
            )

            assert second_result == expected_error

            winning_execution_id = first_result

        else:
            assert second_outcome == "succeeded"

            winning_execution_id = second_result

            if operation == "reserve":
                assert second_result != first_result

            else:
                assert second_result == first_result

        with session_scope(factory) as session:
            executions = session.scalars(
                select(RemediationExecution).where(
                    RemediationExecution.remediation_attempt_id == attempt_id
                )
            ).all()

            assert len(executions) == 1

            persisted = executions[0]

            assert persisted.id == winning_execution_id
            assert persisted.remediation_attempt_id == attempt_id

            assert persisted.plan_snapshot == plan
            assert persisted.review_fingerprint == fingerprint
            assert persisted.fingerprint_version == 1
            assert persisted.operator_id == "concurrency-operator"
            assert persisted.approval_id is None
            assert persisted.changes_state is False
            assert persisted.requires_approval is False
            assert persisted.action_results == []
            assert persisted.finished_at is None
            assert persisted.error_code is None

            if operation == "reserve":
                assert persisted.status == "pending"
                assert persisted.started_at is None

            else:
                assert persisted.status == "running"

                expected_started_at = (
                    first_started_at if first_commits else second_started_at
                )

                assert persisted.started_at == expected_started_at

        if operation == "claim":
            results = [
                {
                    "action": "check_service_health",
                    "status": "succeeded",
                    "details": {
                        "reachable": True,
                    },
                },
                {
                    "action": "inspect_service_metrics",
                    "status": "succeeded",
                    "details": {
                        "error_rate_percent": 100.0,
                    },
                },
            ]

            for index, result in enumerate(results):
                with session_scope(factory) as session:
                    ExecutionRepository(session).record_action_result(
                        winning_execution_id,
                        action_index=index,
                        result=result,
                    )

                    session.commit()

            with session_scope(factory) as session:
                ExecutionRepository(session).finish(
                    winning_execution_id,
                    status="succeeded",
                    finished_at=(second_started_at + timedelta(seconds=1)),
                )

                session.commit()

            with session_scope(factory) as session:
                completed = session.get(
                    RemediationExecution,
                    winning_execution_id,
                )

                assert completed is not None

                assert completed.status == "succeeded"

                assert completed.action_results == results

                assert completed.plan_snapshot == plan

                assert completed.finished_at is not None

                assert completed.error_code is None

    finally:
        engine.dispose()


def test_reset_intent_migration_lifecycle(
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

    engine = create_database_engine(settings)

    table_name = "remediation_reset_intents"

    try:
        command.upgrade(config, "head")

        assert table_name in inspect(engine).get_table_names(schema="opspilot")

        command.downgrade(
            config,
            "0006_remediation_executions",
        )

        tables = inspect(engine).get_table_names(schema="opspilot")

        assert table_name not in tables

        assert "remediation_executions" in tables
        assert "remediation_approvals" in tables

        command.upgrade(config, "head")

        inspector = inspect(engine)

        assert table_name in inspector.get_table_names(schema="opspilot")

        primary_key = inspector.get_pk_constraint(
            table_name,
            schema="opspilot",
        )

        assert primary_key["constrained_columns"] == ["execution_id"]

        unique_constraints = inspector.get_unique_constraints(
            table_name,
            schema="opspilot",
        )

        assert any(
            constraint["column_names"]
            == [
                "fault_instance_id",
                "fault_generation",
            ]
            for constraint in unique_constraints
        )

        foreign_keys = inspector.get_foreign_keys(
            table_name,
            schema="opspilot",
        )

        assert any(
            key["referred_table"] == "remediation_executions"
            and key["options"].get("ondelete") == "RESTRICT"
            for key in foreign_keys
        )

        with engine.connect() as connection:
            trigger = connection.scalar(
                text(
                    """
                    SELECT pg_get_triggerdef(oid)
                    FROM pg_trigger
                    WHERE tgrelid =
                        'opspilot.remediation_reset_intents'::regclass
                    AND tgname =
                        'prevent_reset_intent_mutation'
                    """
                )
            )

            assert trigger is not None

            for operation in (
                "BEFORE",
                "UPDATE",
                "DELETE",
                "TRUNCATE",
                "FOR EACH STATEMENT",
            ):
                assert operation in trigger

    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "first_commits",
    [True, False],
)
def test_concurrent_reset_intent_reservation(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
    first_commits,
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    observed_at = datetime.now(UTC) - timedelta(seconds=30)

    fault = FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="dependency_failure",
        changed_at=observed_at - timedelta(minutes=2),
    )

    plan = {
        "summary": "Recover the sandbox dependency failure",
        "actions": [
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Inspect and recover the sandbox",
                "evidence_ids": ["E1"],
            }
            for action in (
                "check_service_health",
                "inspect_service_metrics",
                "reset_demo_fault",
            )
        ],
        "limitations": [
            "Synthetic integration verification only",
        ],
    }

    diagnostic_results = [
        {
            "action": "check_service_health",
            "status": "succeeded",
            "details": {
                "service_name": "demo-api",
                "health_endpoint_ok": True,
            },
        },
        {
            "action": "inspect_service_metrics",
            "status": "succeeded",
            "details": {
                "service_name": "demo-api",
                "collection_status": "available",
            },
        },
    ]

    execution_ids = []

    first_ready = Event()
    second_ready = Event()
    release_first = Event()

    backend_pids = {}

    try:
        with session_scope(factory) as session:
            incident = Incident(
                id=uuid4(),
                title="Synthetic reset intention incident",
                description="Verify fault episode reservation",
                service_name="demo-api",
                severity="critical",
                status="resolved",
                incident_kind="elevated_error_rate",
                first_observed_at=observed_at,
                last_observed_at=observed_at,
            )

            session.add(incident)
            session.flush()

            investigation = Investigation(
                id=uuid4(),
                incident_id=incident.id,
                model_name="openai/gpt-oss-20b",
                status="completed",
                incident_context={
                    "incident_id": str(incident.id),
                    "service_name": "demo-api",
                    "incident_kind": "elevated_error_rate",
                    "severity": "critical",
                    "title": incident.title,
                    "first_observed_at": observed_at.isoformat(),
                    "last_observed_at": observed_at.isoformat(),
                    "fault_state": fault.model_dump(mode="json"),
                },
                report={
                    "status": "completed",
                    "summary": "Synthetic workload failure",
                    "hypotheses": [
                        {
                            "statement": "Dependency failure is possible",
                            "confidence": "high",
                            "evidence_ids": ["E1"],
                        }
                    ],
                    "recommended_actions": [
                        "Inspect operational evidence",
                    ],
                    "limitations": [
                        "Synthetic integration verification",
                    ],
                },
                evidence=[
                    {
                        "evidence_id": "E1",
                        "source": "prometheus",
                        "observed_at": observed_at.isoformat(),
                        "summary": "error_rate_percent=100%",
                    }
                ],
                tool_calls_used=1,
                error_code=None,
                error_stage=None,
            )

            session.add(investigation)
            session.flush()

            for _ in range(2):
                attempt = RemediationAttempt(
                    id=uuid4(),
                    investigation_id=investigation.id,
                    model_name="openai/gpt-oss-20b",
                    status="planned",
                    plan=plan,
                    abstention=None,
                    risk_level="medium",
                    changes_state=True,
                    requires_approval=True,
                    error_code=None,
                )

                session.add(attempt)
                session.flush()

                fingerprint = compute_review_fingerprint(
                    attempt=attempt,
                    investigation=investigation,
                )

                approval = RemediationApproval(
                    id=uuid4(),
                    remediation_attempt_id=attempt.id,
                    reviewer_id="integration-operator",
                    decision="approved",
                    reason="Synthetic reservation verification",
                    review_fingerprint=fingerprint,
                    fingerprint_version=1,
                )

                session.add(approval)
                session.flush()

                repository = ExecutionRepository(session)

                execution_id = repository.reserve(
                    attempt=attempt,
                    approval_id=approval.id,
                    operator_id="integration-operator",
                    review_fingerprint=fingerprint,
                )

                repository.claim(
                    execution_id,
                    started_at=datetime.now(UTC),
                )

                for index, result in enumerate(diagnostic_results):
                    repository.record_action_result(
                        execution_id,
                        action_index=index,
                        result=result,
                    )

                execution_ids.append(execution_id)

            session.commit()

        evaluated_at = datetime.now(UTC)

        evidence = ResetEvidence(
            fault=fault,
            evaluation_time=evaluated_at,
            scraped_at=evaluated_at - timedelta(seconds=5),
            target_instance="demo-api:8000",
            minimum_sample_count=12,
            availability=1.0,
            request_rate=5.0,
            error_rate_percent=100.0,
            p95_latency_seconds=0.25,
        )

        def first_worker():
            with session_scope(factory) as session:
                backend_pids["first"] = session.scalar(text("SELECT pg_backend_pid()"))

                reserved_id = ResetIntentRepository(session).record_intent(
                    execution_ids[0],
                    evidence=evidence,
                    intended_at=datetime.now(UTC),
                )

                first_ready.set()

                assert release_first.wait(timeout=25)

                if first_commits:
                    session.commit()

                else:
                    session.rollback()

                return reserved_id

        def second_worker():
            with session_scope(factory) as session:
                session.execute(text("SET LOCAL statement_timeout = '20s'"))

                backend_pids["second"] = session.scalar(text("SELECT pg_backend_pid()"))

                second_ready.set()

                try:
                    reserved_id = ResetIntentRepository(session).record_intent(
                        execution_ids[1],
                        evidence=evidence,
                        intended_at=datetime.now(UTC),
                    )

                except ExecutionConflictError as error:
                    assert session.scalar(text("SELECT 1")) == 1

                    return (
                        "conflict",
                        str(error),
                    )

                session.commit()

                return (
                    "succeeded",
                    reserved_id,
                )

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(first_worker)

            try:
                assert first_ready.wait(timeout=10)

                second_future = executor.submit(second_worker)

                assert second_ready.wait(timeout=10)

                assert backend_pids["first"] != backend_pids["second"]

                blocked = False

                deadline = monotonic() + 8

                with session_scope(factory) as observer:
                    while monotonic() < deadline:
                        blocked = observer.scalar(
                            text(
                                "SELECT :first_pid = ANY(pg_blocking_pids(:second_pid))"
                            ),
                            {
                                "first_pid": backend_pids["first"],
                                "second_pid": backend_pids["second"],
                            },
                        )

                        if blocked:
                            break

                        sleep(0.05)

                assert blocked, (
                    "Second reset intention did not block on the first reservation"
                )

                assert not second_future.done()

            finally:
                release_first.set()

            first_result = first_future.result(timeout=25)

            second_outcome, second_result = second_future.result(timeout=25)

        assert first_result == execution_ids[0]

        if first_commits:
            assert second_outcome == "conflict"

            assert second_result == ("Reset intention already reserved")

            winning_execution_id = execution_ids[0]

        else:
            assert second_outcome == "succeeded"

            assert second_result == execution_ids[1]

            winning_execution_id = execution_ids[1]

        with session_scope(factory) as session:
            intentions = session.scalars(
                select(RemediationResetIntent).where(
                    RemediationResetIntent.fault_instance_id == fault.instance_id,
                    RemediationResetIntent.fault_generation == fault.generation,
                )
            ).all()

            assert len(intentions) == 1

            persisted = intentions[0]

            assert persisted.execution_id == winning_execution_id

            assert persisted.action_index == 2
            assert persisted.fault_mode == fault.mode

            assert persisted.fault_changed_at == fault.changed_at

            assert persisted.evidence_evaluated_at == evidence.evaluation_time

            assert persisted.scraped_at == (evidence.scraped_at)

            assert persisted.evidence_snapshot == {
                "target_instance": evidence.target_instance,
                "minimum_sample_count": evidence.minimum_sample_count,
                "availability": evidence.availability,
                "request_rate": evidence.request_rate,
                "error_rate_percent": evidence.error_rate_percent,
                "p95_latency_seconds": evidence.p95_latency_seconds,
            }

            for execution_id in execution_ids:
                execution = session.get(
                    RemediationExecution,
                    execution_id,
                )

                assert execution is not None
                assert execution.status == "running"

                assert execution.action_results == (diagnostic_results)

            for statement in (
                """
                UPDATE opspilot.remediation_reset_intents
                SET action_index = 3
                WHERE execution_id = :execution_id
                """,
                """
                DELETE FROM opspilot.remediation_reset_intents
                WHERE execution_id = :execution_id
                """,
            ):
                with pytest.raises(DBAPIError) as captured:
                    with session.begin_nested():
                        session.execute(
                            text(statement),
                            {"execution_id": (winning_execution_id)},
                        )

                assert captured.value.orig.sqlstate == "55000"

            with pytest.raises(DBAPIError) as captured:
                with session.begin_nested():
                    session.execute(
                        text("TRUNCATE TABLE opspilot.remediation_reset_intents")
                    )

            assert captured.value.orig.sqlstate in (
                "55000",
                "42501",
            )

            intent_table = RemediationResetIntent.__table__

            duplicate_values = {
                column.name: getattr(persisted, column.name)
                for column in intent_table.columns
            }

            duplicate_values["fault_generation"] += 1

            with pytest.raises(IntegrityError) as captured:
                with session.begin_nested():
                    session.execute(intent_table.insert().values(**duplicate_values))

            assert captured.value.orig.sqlstate == "23505"

            losing_execution_id = next(
                execution_id
                for execution_id in execution_ids
                if execution_id != winning_execution_id
            )

            candidate_values = {
                **duplicate_values,
                "execution_id": losing_execution_id,
            }

            for overrides in (
                {"fault_generation": 0},
                {"fault_mode": "normal"},
                {"action_index": 1},
                {"evidence_snapshot": []},
                {
                    "scraped_at": (persisted.intended_at - timedelta(seconds=16)),
                },
            ):
                with pytest.raises(IntegrityError) as captured:
                    with session.begin_nested():
                        session.execute(
                            intent_table.insert().values(
                                **{
                                    **candidate_values,
                                    **overrides,
                                }
                            )
                        )

                assert captured.value.orig.sqlstate == "23514"

            assert session.scalar(text("SELECT 1")) == 1

            session.refresh(persisted)

            assert persisted.action_index == 2

            assert persisted.fault_generation == (fault.generation)

            session.commit()

        received_at = datetime.now(UTC)

        acknowledged_fault = FaultState(
            instance_id=fault.instance_id,
            generation=fault.generation + 1,
            mode="normal",
            changed_at=received_at,
        )

        reset_result = {
            "action": "reset_demo_fault",
            "status": "succeeded",
            "details": {
                "service_name": "demo-api",
                "before": fault.model_dump(mode="json"),
                "after": acknowledged_fault.model_dump(
                    mode="json",
                ),
            },
        }

        completed_results = [
            *diagnostic_results,
            reset_result,
        ]

        def assert_running_execution(
            session,
            execution_id,
        ):
            execution = session.get(
                RemediationExecution,
                execution_id,
                populate_existing=True,
            )

            assert execution is not None
            assert execution.status == "running"
            assert execution.action_results == diagnostic_results
            assert execution.acknowledgement_received_at is None
            assert execution.verification_result is None
            assert execution.finished_at is None
            assert execution.error_code is None

        def assert_pending_recovery(session):
            execution = session.get(
                RemediationExecution,
                winning_execution_id,
                populate_existing=True,
            )

            assert execution is not None
            assert execution.status == "pending_recovery"
            assert execution.action_results == completed_results

            assert execution.acknowledgement_received_at == received_at

            assert execution.verification_result is None
            assert execution.finished_at is None
            assert execution.error_code is None

        with session_scope(factory) as session:
            with pytest.raises(
                ExecutionConflictError,
                match="Reset intention not found",
            ):
                ExecutionRepository(
                    session,
                ).record_reset_acknowledgement(
                    losing_execution_id,
                    action_index=2,
                    result=reset_result,
                    acknowledgement_received_at=received_at,
                )

            assert_running_execution(
                session,
                losing_execution_id,
            )

            assert session.scalar(text("SELECT 1")) == 1

            session.rollback()

        with session_scope(factory) as session:
            ExecutionRepository(
                session,
            ).record_reset_acknowledgement(
                winning_execution_id,
                action_index=2,
                result=reset_result,
                acknowledgement_received_at=received_at,
            )

            assert_pending_recovery(session)

            with session_scope(factory) as observer:
                assert_running_execution(
                    observer,
                    winning_execution_id,
                )

            session.rollback()

        with session_scope(factory) as observer:
            assert_running_execution(
                observer,
                winning_execution_id,
            )

            intent = observer.get(
                RemediationResetIntent,
                winning_execution_id,
            )

            assert intent is not None

            assert intent.fault_generation == fault.generation

        with session_scope(factory) as session:
            ExecutionRepository(
                session,
            ).record_reset_acknowledgement(
                winning_execution_id,
                action_index=2,
                result=reset_result,
                acknowledgement_received_at=received_at,
            )

            session.commit()

        with session_scope(factory) as observer:
            assert_pending_recovery(observer)

            assert_running_execution(
                observer,
                losing_execution_id,
            )

            intent = observer.get(
                RemediationResetIntent,
                winning_execution_id,
            )

            assert intent is not None

            assert intent.fault_generation == fault.generation

            assert intent.action_index == 2

        with session_scope(factory) as session:
            with pytest.raises(
                ExecutionConflictError,
                match="Execution is not running",
            ):
                ExecutionRepository(
                    session,
                ).record_reset_acknowledgement(
                    winning_execution_id,
                    action_index=2,
                    result=reset_result,
                    acknowledgement_received_at=(received_at + timedelta(seconds=1)),
                )

            assert_pending_recovery(session)

            assert session.scalar(text("SELECT 1")) == 1

            session.rollback()

        with session_scope(factory) as observer:
            assert_pending_recovery(observer)

            assert_running_execution(
                observer,
                losing_execution_id,
            )

    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("scenario", "expected_error", "intent_expected"),
    [
        (
            "matching",
            "fault_state_changed",
            True,
        ),
        (
            "reset_acknowledged",
            None,
            True,
        ),
        (
            "post_commit_resolved_incident",
            "incident_not_active",
            True,
        ),
        (
            "resolved_incident",
            "incident_not_active",
            False,
        ),
        (
            "expired_evidence",
            "reset_evidence_expired",
            False,
        ),
        (
            "invalid_diagnostic",
            "execution_not_ready_for_reset",
            False,
        ),
        (
            "reset_rejected",
            "reset_rejected",
            True,
        ),
        (
            "reset_timeout",
            "reset_outcome_unknown",
            True,
        ),
        (
            "reset_server_error",
            "reset_outcome_unknown",
            True,
        ),
        (
            "reset_invalid_acknowledgement",
            "invalid_reset_acknowledgement",
            True,
        ),
        (
            "reset_dispatch_interrupted",
            "Synthetic interrupted reset execution",
            True,
        ),
        (
            "reset_result_rolled_back",
            "Synthetic interrupted reset execution",
            True,
        ),
        (
            "reset_result_commit_ack_lost",
            "Synthetic interrupted reset execution",
            True,
        ),
        (
            "reset_finalization_rolled_back",
            "Synthetic interrupted reset execution",
            True,
        ),
        (
            "reset_finalization_commit_ack_lost",
            "Synthetic interrupted reset execution",
            True,
        ),
        (
            "resolution_after_pending_reservation",
            None,
            False,
        ),
        (
            "resolution_after_running_reservation",
            None,
            False,
        ),
        (
            "resolution_before_reservation",
            None,
            False,
        ),
    ],
)
def test_execution_service_persists_reset_intent(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
    scenario,
    expected_error,
    intent_expected,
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

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    now = datetime.now(UTC)
    observed_at = now - timedelta(seconds=30)

    incident_id = uuid4()
    investigation_id = uuid4()
    attempt_id = uuid4()
    approval_id = uuid4()

    authorization_rows = (
        (RemediationAttempt, attempt_id),
        (Investigation, investigation_id),
        (Incident, incident_id),
        (RemediationApproval, approval_id),
    )

    operator_id = "integration-operator"

    fault = FaultState(
        instance_id=uuid4(),
        generation=7,
        mode="high_latency",
        changed_at=observed_at - timedelta(minutes=2),
    )

    actions = (
        "check_service_health",
        "inspect_service_metrics",
        "reset_demo_fault",
    )

    plan = {
        "summary": "Recover the sandbox latency fault",
        "actions": [
            {
                "action": action,
                "target_service": "demo-api",
                "reason": "Inspect and recover the sandbox",
                "evidence_ids": ["E1"],
            }
            for action in actions
        ],
        "limitations": [
            "Recovery requires independent verification",
        ],
    }

    diagnostics = [
        {
            "action": "check_service_health",
            "status": "succeeded",
            "details": {
                "service_name": "demo-api",
                "health_endpoint_ok": scenario != "invalid_diagnostic",
            },
        },
        {
            "action": "inspect_service_metrics",
            "status": "succeeded",
            "details": {
                "service_name": "demo-api",
                "collection_status": "available",
            },
        },
    ]

    evidence = ResetEvidence(
        fault=fault,
        evaluation_time=now,
        scraped_at=now - timedelta(seconds=5),
        target_instance="demo-api:8000",
        minimum_sample_count=12,
        availability=1.0,
        request_rate=5.0,
        error_rate_percent=0.0,
        p95_latency_seconds=0.9,
    )

    clock = Mock(side_effect=lambda: datetime.now(UTC))

    started_at = None

    dispatcher = Mock(spec=ActionDispatcher)

    dispatcher.get_fault_state.return_value = fault

    reset_outcomes = {
        "reset_rejected": ("failed", 403),
        "reset_timeout": ("indeterminate", None),
        "reset_server_error": ("indeterminate", 500),
        "reset_invalid_acknowledgement": ("indeterminate", 200),
    }

    interruption_scenarios = {
        "reset_dispatch_interrupted": ("running", False),
        "reset_result_rolled_back": ("running", False),
        "reset_result_commit_ack_lost": ("pending_recovery", True),
        "reset_finalization_rolled_back": ("running", True),
        "reset_finalization_commit_ack_lost": ("blocked", True),
    }

    acknowledgement_scenarios = (
        "reset_acknowledged",
        "reset_result_rolled_back",
        "reset_result_commit_ack_lost",
    )

    reset_http_requests = []

    dispatch_expected = scenario in (
        "matching",
        "reset_acknowledged",
        *reset_outcomes,
        *interruption_scenarios,
    )

    reset_result = {
        "action": "reset_demo_fault",
        "status": "blocked",
        "error_code": "fault_state_changed",
        "details": {
            "service_name": "demo-api",
            "before": fault.model_dump(mode="json"),
            "http_status": 409,
        },
    }
    if scenario in reset_outcomes:
        reset_status, http_status = reset_outcomes[scenario]

        reset_result = {
            "action": "reset_demo_fault",
            "status": reset_status,
            "error_code": expected_error,
            "details": {
                "service_name": "demo-api",
                "before": fault.model_dump(mode="json"),
            },
        }

        if http_status is not None and http_status != 200:
            reset_result["details"]["http_status"] = http_status

    def handle_reset_request(request):
        reset_http_requests.append(request)

        assert scenario in reset_outcomes
        assert request.method == "POST"
        assert request.url.path == "/internal/faults/reset"

        assert request.headers["X-Demo-Fault-Token"] == "synthetic-reset-token"

        assert json.loads(request.content) == {
            "instance_id": str(fault.instance_id),
            "generation": fault.generation,
        }

        if scenario == "reset_timeout":
            raise httpx.ReadTimeout(
                "Synthetic reset request timeout",
                request=request,
            )

        return httpx.Response(
            status_code=reset_outcomes[scenario][1],
            json={"unexpected": True},
        )

    try:
        with session_scope(factory) as session:
            incident = Incident(
                id=incident_id,
                title="Synthetic sandbox latency incident",
                description="Verify durable execution orchestration",
                service_name="demo-api",
                severity="critical",
                status="open",
                incident_kind="high_latency",
                first_observed_at=observed_at,
                last_observed_at=observed_at,
                created_at=observed_at,
            )

            session.add(incident)
            session.flush()

            investigation = Investigation(
                id=investigation_id,
                incident_id=incident_id,
                model_name="openai/gpt-oss-20b",
                status="completed",
                incident_context={
                    "incident_id": str(incident_id),
                    "service_name": "demo-api",
                    "incident_kind": "high_latency",
                    "severity": "critical",
                    "title": incident.title,
                    "first_observed_at": observed_at.isoformat(),
                    "last_observed_at": observed_at.isoformat(),
                    "fault_state": fault.model_dump(mode="json"),
                },
                report={
                    "status": "completed",
                    "summary": "Elevated sandbox latency",
                    "hypotheses": [
                        {
                            "statement": "Workload latency is elevated",
                            "confidence": "high",
                            "evidence_ids": ["E1"],
                        }
                    ],
                    "recommended_actions": [
                        "Inspect operational metrics",
                    ],
                    "limitations": [
                        "Recovery requires independent verification",
                    ],
                },
                evidence=[
                    {
                        "evidence_id": "E1",
                        "source": "prometheus",
                        "observed_at": observed_at.isoformat(),
                        "summary": "p95_latency_seconds=0.9",
                    }
                ],
                tool_calls_used=1,
                created_at=observed_at + timedelta(seconds=5),
            )

            session.add(investigation)
            session.flush()

            attempt = RemediationAttempt(
                id=attempt_id,
                investigation_id=investigation_id,
                model_name="openai/gpt-oss-20b",
                status="planned",
                plan=plan,
                risk_level="medium",
                changes_state=True,
                requires_approval=True,
                created_at=observed_at + timedelta(seconds=10),
            )

            session.add(attempt)
            session.flush()

            fingerprint = compute_review_fingerprint(
                attempt=attempt,
                investigation=investigation,
            )

            approval = RemediationApproval(
                id=approval_id,
                remediation_attempt_id=attempt_id,
                reviewer_id=operator_id,
                decision="approved",
                reason="Synthetic reset integration verification",
                review_fingerprint=fingerprint,
                fingerprint_version=1,
                decided_at=observed_at + timedelta(seconds=15),
            )

            session.add(approval)
            session.commit()

        if scenario in (
            "resolution_after_pending_reservation",
            "resolution_after_running_reservation",
            "resolution_before_reservation",
        ):
            _verify_incident_resolution_concurrency(
                factory=factory,
                incident_id=incident_id,
                attempt_id=attempt_id,
                fingerprint=fingerprint,
                operator_id=operator_id,
                observed_at=observed_at,
                scenario=scenario,
            )

            return

        def collect_evidence(*, authorized_fault, evaluation_time):
            nonlocal evidence, started_at

            assert authorized_fault == fault

            evidence = replace(
                evidence,
                evaluation_time=evaluation_time,
                scraped_at=evaluation_time - timedelta(seconds=5),
            )

            with session_scope(factory) as observer:
                execution = observer.scalar(
                    select(RemediationExecution).where(
                        RemediationExecution.remediation_attempt_id == attempt_id
                    )
                )

                assert execution is not None
                assert execution.status == "running"
                assert execution.approval_id == approval_id
                assert execution.action_results == diagnostics

                assert execution.started_at is not None

                started_at = execution.started_at

                assert execution.created_at <= started_at <= evaluation_time

                assert (
                    observer.get(
                        RemediationResetIntent,
                        execution.id,
                    )
                    is None
                )

                if scenario == "resolved_incident":
                    persisted_incident = observer.get(
                        Incident,
                        incident_id,
                    )

                    assert persisted_incident is not None

                    persisted_incident.status = "resolved"

                    observer.commit()

            clock.side_effect = None
            clock.return_value = evaluation_time

            if scenario == "expired_evidence":
                clock.return_value = evaluation_time + timedelta(seconds=11)

            return evidence

        dispatcher.collect_reset_evidence.side_effect = collect_evidence

        if scenario == "post_commit_resolved_incident":
            original_record_intent = ResetIntentRepository.record_intent

            def record_intent_then_schedule_change(
                repository,
                execution_id,
                *,
                evidence,
                intended_at,
            ):
                result = original_record_intent(
                    repository,
                    execution_id,
                    evidence=evidence,
                    intended_at=intended_at,
                )

                def resolve_incident_after_commit():
                    clock.side_effect = None

                    with session_scope(factory) as observer:
                        intent = observer.get(
                            RemediationResetIntent,
                            execution_id,
                        )

                        assert intent is not None

                        persisted_incident = observer.get(
                            Incident,
                            incident_id,
                            with_for_update={"nowait": True},
                        )

                        assert persisted_incident is not None
                        assert persisted_incident.status == "open"

                        persisted_incident.status = "resolved"

                        observer.commit()

                    return clock.return_value

                clock.side_effect = resolve_incident_after_commit

                return result

            monkeypatch.setattr(
                ResetIntentRepository,
                "record_intent",
                record_intent_then_schedule_change,
            )

        def execute_action(
            action,
            *,
            evaluation_time,
            expected_fault=None,
        ):
            if action.action == "check_service_health":
                assert expected_fault is None

                return diagnostics[0]

            if action.action == "inspect_service_metrics":
                assert expected_fault is None

                return diagnostics[1]

            assert action.action == "reset_demo_fault"
            assert dispatch_expected
            assert expected_fault == fault
            assert evaluation_time == evidence.evaluation_time
            assert dispatcher.execute.call_count == 3

            with session_scope(factory) as observer:
                execution = observer.scalar(
                    select(RemediationExecution).where(
                        RemediationExecution.remediation_attempt_id == attempt_id
                    )
                )

                assert execution is not None
                assert execution.status == "running"
                assert execution.action_results == diagnostics
                assert execution.approval_id == approval_id
                assert execution.review_fingerprint == fingerprint
                assert execution.finished_at is None

                intent = observer.get(
                    RemediationResetIntent,
                    execution.id,
                )

                assert intent is not None
                assert intent.execution_id == execution.id
                assert intent.action_index == 2
                assert intent.fault_instance_id == fault.instance_id
                assert intent.fault_generation == fault.generation
                assert intent.fault_mode == fault.mode
                assert intent.fault_changed_at == fault.changed_at
                assert intent.intended_at == evaluation_time
                assert intent.evidence_evaluated_at == evidence.evaluation_time
                assert intent.scraped_at == evidence.scraped_at

            for model, identity in authorization_rows:
                with pytest.raises(DBAPIError) as captured:
                    with session_scope(factory) as lock_probe:
                        locked_record = lock_probe.scalar(
                            select(model)
                            .where(model.id == identity)
                            .with_for_update(nowait=True)
                        )

                        assert locked_record is not None

                assert captured.value.orig.sqlstate == "55P03"

            if scenario in acknowledgement_scenarios:
                recovered_fault = fault.model_copy(
                    update={
                        "generation": fault.generation + 1,
                        "mode": "normal",
                        "changed_at": evaluation_time,
                    },
                )

                reset_result["status"] = "succeeded"
                reset_result.pop("error_code")

                reset_result["details"] = {
                    "service_name": "demo-api",
                    "before": fault.model_dump(mode="json"),
                    "after": recovered_fault.model_dump(mode="json"),
                }

            if scenario == "reset_dispatch_interrupted":
                raise RuntimeError(expected_error)

            if scenario in reset_outcomes:
                with httpx.Client(
                    base_url="http://demo-api:8000",
                    transport=httpx.MockTransport(
                        handle_reset_request,
                    ),
                    timeout=5.0,
                ) as demo_http:
                    fault_client = FaultControlClient(
                        demo_http=demo_http,
                        fault_token="synthetic-reset-token",
                    )

                    return fault_client.reset_demo_fault(
                        expected_state=expected_fault,
                    )

            if scenario in acknowledgement_scenarios:
                clock.return_value = evaluation_time + timedelta(seconds=2)

            return reset_result

        dispatcher.execute.side_effect = execute_action

        def interrupt_after_commit(repository):
            original_commit = repository._session.commit

            def commit_then_interrupt():
                original_commit()

                raise SQLAlchemyError(expected_error)

            monkeypatch.setattr(
                repository._session,
                "commit",
                commit_then_interrupt,
            )

        if scenario in (
            "reset_result_rolled_back",
            "reset_result_commit_ack_lost",
        ):
            original_record_acknowledgement = (
                ExecutionRepository.record_reset_acknowledgement
            )

            def interrupted_record_acknowledgement(
                repository,
                execution_id,
                *,
                action_index,
                result,
                acknowledgement_received_at,
            ):
                assert action_index == 2

                assert acknowledgement_received_at == (
                    evidence.evaluation_time + timedelta(seconds=2)
                )

                original_record_acknowledgement(
                    repository,
                    execution_id,
                    action_index=action_index,
                    result=result,
                    acknowledgement_received_at=(acknowledgement_received_at),
                )

                if scenario == "reset_result_rolled_back":
                    raise SQLAlchemyError(expected_error)

                interrupt_after_commit(repository)

            monkeypatch.setattr(
                ExecutionRepository,
                "record_reset_acknowledgement",
                interrupted_record_acknowledgement,
            )

        elif scenario in (
            "reset_finalization_rolled_back",
            "reset_finalization_commit_ack_lost",
        ):
            original_finish = ExecutionRepository.finish

            def interrupted_finish(
                repository,
                execution_id,
                **kwargs,
            ):
                original_finish(
                    repository,
                    execution_id,
                    **kwargs,
                )

                if scenario == "reset_finalization_rolled_back":
                    raise SQLAlchemyError(expected_error)

                interrupt_after_commit(repository)

            monkeypatch.setattr(
                ExecutionRepository,
                "finish",
                interrupted_finish,
            )

        service = ExecutionService(
            session_factory=factory,
            dispatcher=dispatcher,
            clock=clock,
        )

        def assert_durable_recovery_context(execution_identity):
            with session_scope(factory) as observer:
                persisted_execution = observer.get(
                    RemediationExecution,
                    execution_identity,
                )

                persisted_intent = observer.get(
                    RemediationResetIntent,
                    execution_identity,
                )

                assert persisted_execution is not None
                assert persisted_intent is not None

                assert persisted_execution.status == ("pending_recovery")

                context = reconstruct_recovery_context(
                    execution=persisted_execution,
                    intent=persisted_intent,
                )

                assert not observer.new
                assert not observer.dirty
                assert not observer.deleted

            assert context.execution_id == execution_identity

            assert context.reset_evidence == evidence

            assert context.acknowledged_fault == (
                FaultState.model_validate(
                    reset_result["details"]["after"],
                )
            )

            assert context.acknowledgement_received_at == (
                evidence.evaluation_time + timedelta(seconds=2)
            )

            expected_recovery_start = max(
                context.acknowledged_fault.changed_at,
                context.acknowledgement_received_at,
            )

            assert context.recovery_started_at == expected_recovery_start

            assert context.earliest_verification_at == (
                expected_recovery_start + timedelta(seconds=75)
            )

            assert dispatcher.execute.call_count == 3

            dispatcher.verify_recovery.assert_not_called()

            with session_scope(factory) as observer:
                reloaded_execution = observer.get(
                    RemediationExecution,
                    execution_identity,
                    with_for_update={"nowait": True},
                )

                reloaded_intent = observer.get(
                    RemediationResetIntent,
                    execution_identity,
                )

                assert reloaded_execution is not None
                assert reloaded_intent is not None

                reconstructed_context = reconstruct_recovery_context(
                    execution=reloaded_execution,
                    intent=reloaded_intent,
                )

                assert not observer.dirty

            assert reconstructed_context == context

            recovery_dispatcher = Mock(
                spec=ActionDispatcher,
            )

            recovery_clock = Mock()

            recovery_factory = create_session_factory(
                engine,
            )

            def read_recovery_clock():
                assert engine.pool.checkedout() == 0

                return recovery_clock.return_value

            recovery_clock.side_effect = read_recovery_clock

            recovery_service = ExecutionService(
                session_factory=recovery_factory,
                dispatcher=recovery_dispatcher,
                clock=recovery_clock,
            )

            boundary = context.earliest_verification_at

            first_query_at = boundary.replace(
                microsecond=(boundary.microsecond // 1000 * 1000),
            )

            if first_query_at < boundary:
                first_query_at += timedelta(
                    milliseconds=1,
                )

            def assert_pending_context_unchanged():
                with session_scope(
                    recovery_factory,
                ) as observer:
                    current_execution = observer.get(
                        RemediationExecution,
                        execution_identity,
                        with_for_update={"nowait": True},
                    )

                    current_intent = observer.get(
                        RemediationResetIntent,
                        execution_identity,
                    )

                    assert current_execution is not None
                    assert current_intent is not None

                    assert current_execution.status == ("pending_recovery")

                    assert current_execution.finished_at is None
                    assert current_execution.error_code is None

                    assert current_execution.verification_result is None

                    assert current_execution.action_results == [
                        *diagnostics,
                        reset_result,
                    ]

                    assert (
                        reconstruct_recovery_context(
                            execution=current_execution,
                            intent=current_intent,
                        )
                        == context
                    )

                    assert not observer.dirty

                assert engine.pool.checkedout() == 0

            if scenario == "reset_acknowledged":
                _verify_recovery_attempt_constraints(
                    engine=engine,
                    execution_identity=execution_identity,
                    started_at=first_query_at,
                )

                assert_pending_context_unchanged()

            for premature_time in (
                context.recovery_started_at,
                first_query_at - timedelta(microseconds=1),
            ):
                recovery_clock.reset_mock()
                recovery_clock.return_value = premature_time

                with pytest.raises(
                    ExecutionSafetyError,
                    match="recovery_window_incomplete",
                ) as captured:
                    recovery_service.prepare_recovery(
                        execution_id=execution_identity,
                    )

                assert captured.value.code == ("recovery_window_incomplete")

                recovery_clock.assert_called_once_with()

                assert_pending_context_unchanged()

            for eligible_time in (
                first_query_at,
                first_query_at + timedelta(days=1),
            ):
                recovery_clock.reset_mock()
                recovery_clock.return_value = eligible_time

                prepared_context = recovery_service.prepare_recovery(
                    execution_id=execution_identity,
                )

                assert prepared_context == context

                recovery_clock.assert_called_once_with()

                assert_pending_context_unchanged()

            recovery_clock.reset_mock()

            with pytest.raises(
                LookupError,
                match="Execution not found",
            ):
                recovery_service.prepare_recovery(
                    execution_id=uuid4(),
                )

            recovery_clock.assert_not_called()

            assert engine.pool.checkedout() == 0

            assert recovery_dispatcher.mock_calls == []

            assert dispatcher.execute.call_count == 3

            dispatcher.verify_recovery.assert_not_called()

            recovery_clock.reset_mock()
            recovery_clock.return_value = first_query_at - timedelta(microseconds=1)

            with pytest.raises(
                ExecutionSafetyError,
                match="recovery_window_incomplete",
            ):
                recovery_service.verify_recovery(
                    execution_id=execution_identity,
                )

            recovery_clock.assert_called_once_with()

            assert recovery_dispatcher.mock_calls == []

            assert_pending_context_unchanged()

            verified_evidence = RecoveryEvidence(
                fault=context.acknowledged_fault,
                evaluation_time=first_query_at,
                scraped_at=(first_query_at - timedelta(seconds=5)),
                target_instance=(context.reset_evidence.target_instance),
                minimum_sample_count=12,
                health_endpoint_ok=True,
                availability=1.0,
                request_rate=5.0,
                error_rate_percent=0.0,
                p95_latency_seconds=0.12,
            )

            verification_scenarios = (
                (
                    "verified",
                    verified_evidence,
                    None,
                ),
                (
                    "fault_changed",
                    None,
                    "recovery_fault_state_changed",
                ),
                (
                    "unhealthy_metrics",
                    replace(
                        verified_evidence,
                        error_rate_percent=10.0,
                    ),
                    "recovery_error_rate_elevated",
                ),
                (
                    "expired_evidence",
                    verified_evidence,
                    "recovery_evidence_expired",
                ),
                (
                    "verified_again",
                    verified_evidence,
                    None,
                ),
            )

            def verify_independently(
                *,
                verification_scenario,
                returned_evidence,
                **kwargs,
            ):
                assert engine.pool.checkedout() == 0

                assert kwargs == {
                    "reset_evidence": (context.reset_evidence),
                    "acknowledged_fault": (context.acknowledged_fault),
                    "acknowledgement_received_at": (
                        context.acknowledgement_received_at
                    ),
                    "clock": recovery_clock,
                }

                assert_pending_context_unchanged()

                if verification_scenario == "fault_changed":
                    raise ExecutionSafetyError(
                        "recovery_fault_state_changed",
                    )

                if verification_scenario == "expired_evidence":
                    recovery_clock.return_value = (
                        verified_evidence.scraped_at + timedelta(seconds=16)
                    )

                else:
                    recovery_clock.return_value = first_query_at + timedelta(seconds=2)

                return returned_evidence

            for (
                verification_scenario,
                returned_evidence,
                verification_error,
            ) in verification_scenarios:
                recovery_dispatcher.reset_mock()

                recovery_clock.reset_mock()
                recovery_clock.return_value = first_query_at

                recovery_dispatcher.verify_recovery.side_effect = partial(
                    verify_independently,
                    verification_scenario=verification_scenario,
                    returned_evidence=returned_evidence,
                )

                if verification_error is None:
                    result = recovery_service.verify_recovery(
                        execution_id=execution_identity,
                    )

                    assert result == verified_evidence

                    assert isinstance(
                        result,
                        RecoveryEvidence,
                    )

                else:
                    with pytest.raises(
                        ExecutionSafetyError,
                        match=verification_error,
                    ) as captured:
                        recovery_service.verify_recovery(
                            execution_id=execution_identity,
                        )

                    assert captured.value.code == (verification_error)

                recovery_dispatcher.verify_recovery.assert_called_once_with(
                    reset_evidence=context.reset_evidence,
                    acknowledged_fault=context.acknowledged_fault,
                    acknowledgement_received_at=(context.acknowledgement_received_at),
                    clock=recovery_clock,
                )

                assert len(recovery_dispatcher.mock_calls) == 1

                assert recovery_clock.call_count == (
                    1 if verification_scenario == "fault_changed" else 2
                )

                assert engine.pool.checkedout() == 0

                assert_pending_context_unchanged()

            recovery_dispatcher.reset_mock()

            recovery_clock.reset_mock()

            with pytest.raises(
                LookupError,
                match="Execution not found",
            ):
                recovery_service.verify_recovery(
                    execution_id=uuid4(),
                )

            recovery_clock.assert_not_called()

            assert recovery_dispatcher.mock_calls == []

            assert engine.pool.checkedout() == 0

            assert dispatcher.execute.call_count == 3

            dispatcher.verify_recovery.assert_not_called()

            def snapshot_record(record):
                return {
                    column.name: getattr(record, column.name)
                    for column in record.__table__.columns
                }

            def load_attempts(session):
                return session.scalars(
                    select(RemediationRecoveryAttempt)
                    .where(
                        RemediationRecoveryAttempt.execution_id == execution_identity,
                    )
                    .order_by(
                        RemediationRecoveryAttempt.attempt_number,
                    ),
                ).all()

            def read_attempt_history():
                with session_scope(recovery_factory) as observer:
                    history = [
                        snapshot_record(attempt) for attempt in load_attempts(observer)
                    ]

                assert engine.pool.checkedout() == 0

                return history

            with session_scope(recovery_factory) as observer:
                original_execution = snapshot_record(
                    observer.get(
                        RemediationExecution,
                        execution_identity,
                    ),
                )

                original_intent = snapshot_record(
                    observer.get(
                        RemediationResetIntent,
                        execution_identity,
                    ),
                )

            assert read_attempt_history() == []

            def evidence_for(started_at):
                return replace(
                    verified_evidence,
                    evaluation_time=started_at,
                    scraped_at=(started_at - timedelta(seconds=5)),
                )

            def expected_verification_result(evidence):
                return {
                    "status": "verified",
                    "evidence": {
                        "fault": evidence.fault.model_dump(
                            mode="json",
                        ),
                        "evaluation_time": (evidence.evaluation_time.isoformat()),
                        "scraped_at": (evidence.scraped_at.isoformat()),
                        "target_instance": evidence.target_instance,
                        "minimum_sample_count": (evidence.minimum_sample_count),
                        "health_endpoint_ok": True,
                        "availability": evidence.availability,
                        "request_rate": evidence.request_rate,
                        "error_rate_percent": (evidence.error_rate_percent),
                        "p95_latency_seconds": (evidence.p95_latency_seconds),
                    },
                }

            def assert_persisted_success(
                *,
                evidence,
                finished_at,
                attempt_number,
            ):
                with session_scope(recovery_factory) as observer:
                    persisted_execution = observer.get(
                        RemediationExecution,
                        execution_identity,
                        with_for_update={"nowait": True},
                    )

                    persisted_intent = observer.get(
                        RemediationResetIntent,
                        execution_identity,
                    )

                    attempts = load_attempts(observer)

                    assert len(attempts) == attempt_number

                    assert snapshot_record(
                        persisted_execution,
                    ) == {
                        **original_execution,
                        "status": "succeeded",
                        "finished_at": finished_at,
                        "error_code": None,
                        "verification_result": (
                            expected_verification_result(
                                evidence,
                            )
                        ),
                    }

                    assert (
                        snapshot_record(
                            persisted_intent,
                        )
                        == original_intent
                    )

                    assert attempts[-1].status == "succeeded"

                    assert attempts[-1].finished_at == (finished_at)

                    assert attempts[-1].error_code is None

                    assert not observer.dirty

                assert engine.pool.checkedout() == 0

            original_record_success = RecoveryAttemptRepository.record_success

            def attempt_completion(
                *,
                started_at,
                attempt_number,
                outcome,
            ):
                evidence = evidence_for(started_at)

                completed_at = started_at + timedelta(seconds=2)

                finished_at = started_at + timedelta(seconds=3)

                if outcome == "expired":
                    finished_at = started_at + timedelta(seconds=11)

                elif outcome == "clock_regression":
                    finished_at = completed_at - timedelta(microseconds=1)

                history_before = read_attempt_history()

                assert len(history_before) == attempt_number - 1

                recovery_clock.reset_mock()

                recovery_dispatcher.reset_mock()

                recovery_clock.side_effect = [
                    started_at,
                    completed_at,
                    finished_at,
                    finished_at,
                ]

                reserved_attempts = []

                def verify_for_completion(**kwargs):
                    assert engine.pool.checkedout() == 0

                    assert kwargs == {
                        "reset_evidence": context.reset_evidence,
                        "acknowledged_fault": (context.acknowledged_fault),
                        "acknowledgement_received_at": (
                            context.acknowledgement_received_at
                        ),
                        "clock": recovery_clock,
                    }

                    assert_pending_context_unchanged()

                    history = read_attempt_history()

                    assert len(history) == attempt_number

                    assert history[:-1] == history_before

                    attempt = history[-1]

                    assert attempt["status"] == "running"

                    assert attempt["started_at"] == started_at

                    assert attempt["finished_at"] is None

                    assert attempt["error_code"] is None

                    assert attempt["lease_expires_at"] == min(
                        started_at + timedelta(seconds=60),
                        context.recovery_started_at + timedelta(minutes=5),
                    )

                    reserved_attempts.append(attempt)

                    return evidence

                recovery_dispatcher.verify_recovery.side_effect = verify_for_completion

                with monkeypatch.context() as patch:

                    def observe_settlement(
                        repository,
                        **kwargs,
                    ):
                        original_record_success(
                            repository,
                            **kwargs,
                        )

                        transaction = repository._session

                        transaction_execution = transaction.get(
                            RemediationExecution,
                            execution_identity,
                        )

                        transaction_attempt = transaction.get(
                            RemediationRecoveryAttempt,
                            (
                                execution_identity,
                                attempt_number,
                            ),
                        )

                        assert transaction_execution.status == ("succeeded")

                        assert transaction_attempt.status == ("succeeded")

                        assert transaction_execution.finished_at == (finished_at)

                        assert transaction_attempt.finished_at == (finished_at)

                        with session_scope(
                            recovery_factory,
                        ) as observer:
                            visible_execution = observer.get(
                                RemediationExecution,
                                execution_identity,
                            )

                            visible_attempts = load_attempts(
                                observer,
                            )

                            assert (
                                snapshot_record(
                                    visible_execution,
                                )
                                == original_execution
                            )

                            assert [
                                snapshot_record(attempt) for attempt in visible_attempts
                            ] == (history_before + reserved_attempts)

                        if outcome == "rollback":
                            raise SQLAlchemyError(
                                "Synthetic recovery settlement rollback",
                            )

                        if outcome == "commit_ack_lost":
                            original_commit = transaction.commit

                            def commit_then_interrupt():
                                original_commit()

                                raise SQLAlchemyError(
                                    "Synthetic recovery commit acknowledgement lost",
                                )

                            patch.setattr(
                                transaction,
                                "commit",
                                commit_then_interrupt,
                            )

                    patch.setattr(
                        RecoveryAttemptRepository,
                        "record_success",
                        observe_settlement,
                    )

                    if outcome == "expired":
                        assert (
                            recovery_service.complete_recovery(
                                execution_id=execution_identity,
                            )
                            == "retry"
                        )

                    elif outcome == "clock_regression":
                        with pytest.raises(
                            ExecutionSafetyError,
                            match="invalid_recovery_timestamp",
                        ):
                            recovery_service.complete_recovery(
                                execution_id=execution_identity,
                            )

                    elif outcome == "rollback":
                        with pytest.raises(
                            SQLAlchemyError,
                            match="Synthetic recovery settlement rollback",
                        ):
                            recovery_service.complete_recovery(
                                execution_id=execution_identity,
                            )

                    else:
                        assert outcome == "commit_ack_lost"

                        with pytest.raises(
                            SQLAlchemyError,
                            match="Synthetic recovery commit acknowledgement lost",
                        ):
                            recovery_service.complete_recovery(
                                execution_id=execution_identity,
                            )

                recovery_dispatcher.verify_recovery.assert_called_once()

                assert len(recovery_dispatcher.mock_calls) == 1

                assert recovery_clock.call_count == (4 if outcome == "expired" else 3)

                assert engine.pool.checkedout() == 0

                history = read_attempt_history()

                assert history[:-1] == history_before

                assert len(history) == attempt_number

                assert len(reserved_attempts) == 1

                if outcome == "expired":
                    assert history[-1] == {
                        **reserved_attempts[0],
                        "status": "retry",
                        "finished_at": finished_at,
                        "error_code": ("recovery_evidence_expired"),
                    }

                    assert_pending_context_unchanged()

                elif outcome in (
                    "rollback",
                    "clock_regression",
                ):
                    assert history[-1] == reserved_attempts[0]

                    assert_pending_context_unchanged()

                else:
                    assert_persisted_success(
                        evidence=evidence,
                        finished_at=finished_at,
                        attempt_number=attempt_number,
                    )

                return history[-1]

            def reconcile_without_verification(
                *,
                evaluation_time,
                expected_result,
            ):
                restarted_dispatcher = Mock(
                    spec=ActionDispatcher,
                )

                restarted_service = ExecutionService(
                    session_factory=create_session_factory(
                        engine,
                    ),
                    dispatcher=restarted_dispatcher,
                    clock=Mock(
                        return_value=evaluation_time,
                    ),
                )

                assert (
                    restarted_service.complete_recovery(
                        execution_id=execution_identity,
                    )
                    == expected_result
                )

                assert restarted_dispatcher.mock_calls == []

                assert engine.pool.checkedout() == 0

                assert_pending_context_unchanged()

            def reconcile_interruption(attempt):
                lease_expires_at = attempt["lease_expires_at"]

                history_before = read_attempt_history()

                reconcile_without_verification(
                    evaluation_time=(lease_expires_at - timedelta(microseconds=1)),
                    expected_result="in_progress",
                )

                assert read_attempt_history() == (history_before)

                reconcile_without_verification(
                    evaluation_time=lease_expires_at,
                    expected_result="interrupted",
                )

                history = read_attempt_history()

                assert history[:-1] == history_before[:-1]

                assert history[-1] == {
                    **attempt,
                    "status": "interrupted",
                    "finished_at": lease_expires_at,
                    "error_code": ("recovery_attempt_interrupted"),
                }

                reconcile_without_verification(
                    evaluation_time=(
                        lease_expires_at
                        + timedelta(seconds=30)
                        - timedelta(microseconds=1)
                    ),
                    expected_result="waiting_for_retry",
                )

                assert read_attempt_history() == history

                return lease_expires_at + timedelta(seconds=30)

            def assert_concurrent_recovery_completion(
                *,
                started_at,
                attempt_number,
            ):
                evidence = evidence_for(started_at)

                completed_at = started_at + timedelta(seconds=2)

                finished_at = started_at + timedelta(seconds=3)

                history_before = read_attempt_history()

                reservation_barrier = Barrier(2)

                competing_worker_finished = Event()

                blocking_observed = Event()

                reservation_pids = []

                original_reserve = RecoveryAttemptRepository.reserve

                def reserve_with_contention(
                    repository,
                    identity,
                    **kwargs,
                ):
                    assert identity == execution_identity

                    backend_pid = repository._session.scalar(
                        text("SELECT pg_backend_pid()"),
                    )

                    reservation_pids.append(backend_pid)

                    reservation_barrier.wait(timeout=15)

                    assert len(set(reservation_pids)) == 2

                    other_pid = next(
                        pid for pid in reservation_pids if pid != backend_pid
                    )

                    claim = original_reserve(
                        repository,
                        identity,
                        **kwargs,
                    )

                    assert claim.attempt_number == (attempt_number)

                    deadline = monotonic() + 10

                    with session_scope(
                        recovery_factory,
                    ) as observer:
                        while monotonic() < deadline:
                            blockers = observer.scalar(
                                text("SELECT pg_blocking_pids(:pid)"),
                                {"pid": other_pid},
                            )

                            if backend_pid in blockers:
                                blocking_observed.set()

                                break

                            sleep(0.02)

                        assert blocking_observed.is_set()

                        assert [
                            snapshot_record(attempt)
                            for attempt in load_attempts(
                                observer,
                            )
                        ] == history_before

                    return claim

                def complete_in_worker():
                    worker_clock = Mock(
                        side_effect=[
                            started_at,
                            completed_at,
                            finished_at,
                        ],
                    )

                    worker_dispatcher = Mock(
                        spec=ActionDispatcher,
                    )

                    worker_service = ExecutionService(
                        session_factory=create_session_factory(
                            engine,
                        ),
                        dispatcher=worker_dispatcher,
                        clock=worker_clock,
                    )

                    def verify_in_worker(**kwargs):
                        assert kwargs == {
                            "reset_evidence": (context.reset_evidence),
                            "acknowledged_fault": (context.acknowledged_fault),
                            "acknowledgement_received_at": (
                                context.acknowledgement_received_at
                            ),
                            "clock": worker_clock,
                        }

                        assert competing_worker_finished.wait(
                            timeout=15,
                        )

                        assert engine.pool.checkedout() == 0

                        history = read_attempt_history()

                        assert history[:-1] == history_before

                        assert len(history) == attempt_number

                        assert history[-1]["status"] == ("running")

                        assert_pending_context_unchanged()

                        return evidence

                    worker_dispatcher.verify_recovery.side_effect = verify_in_worker

                    result = worker_service.complete_recovery(
                        execution_id=execution_identity,
                    )

                    if result == "in_progress":
                        assert worker_dispatcher.mock_calls == []

                        worker_clock.assert_called_once_with()

                        competing_worker_finished.set()

                    else:
                        assert result == "succeeded"

                        assert worker_clock.call_count == 3

                        worker_dispatcher.verify_recovery.assert_called_once()

                        assert (
                            len(
                                worker_dispatcher.mock_calls,
                            )
                            == 1
                        )

                    worker_dispatcher.execute.assert_not_called()

                    worker_dispatcher.get_fault_state.assert_not_called()

                    worker_dispatcher.collect_reset_evidence.assert_not_called()

                    return result

                with monkeypatch.context() as patch:
                    patch.setattr(
                        RecoveryAttemptRepository,
                        "reserve",
                        reserve_with_contention,
                    )

                    with ThreadPoolExecutor(
                        max_workers=2,
                    ) as executor:
                        first = executor.submit(
                            complete_in_worker,
                        )

                        second = executor.submit(
                            complete_in_worker,
                        )

                        results = [
                            first.result(timeout=30),
                            second.result(timeout=30),
                        ]

                assert sorted(results) == [
                    "in_progress",
                    "succeeded",
                ]

                assert blocking_observed.is_set()

                assert engine.pool.checkedout() == 0

                assert_persisted_success(
                    evidence=evidence,
                    finished_at=finished_at,
                    attempt_number=attempt_number,
                )

                history = read_attempt_history()

                assert history[:-1] == history_before

                assert (
                    len(
                        {attempt["claim_token"] for attempt in history},
                    )
                    == attempt_number
                )

                return evidence, finished_at

            if scenario == "reset_result_commit_ack_lost":
                final_attempt_number = 1

                attempt_completion(
                    started_at=first_query_at,
                    attempt_number=final_attempt_number,
                    outcome="commit_ack_lost",
                )

                final_evidence = evidence_for(first_query_at)

                final_finished_at = first_query_at + timedelta(seconds=3)

            else:
                assert scenario == "reset_acknowledged"

                first_attempt = attempt_completion(
                    started_at=first_query_at,
                    attempt_number=1,
                    outcome="expired",
                )

                second_started_at = first_attempt["finished_at"] + timedelta(seconds=30)

                reconcile_without_verification(
                    evaluation_time=(second_started_at - timedelta(microseconds=1)),
                    expected_result="waiting_for_retry",
                )

                second_attempt = attempt_completion(
                    started_at=second_started_at,
                    attempt_number=2,
                    outcome="clock_regression",
                )

                third_started_at = reconcile_interruption(
                    second_attempt,
                )

                third_attempt = attempt_completion(
                    started_at=third_started_at,
                    attempt_number=3,
                    outcome="rollback",
                )

                fourth_started_at = reconcile_interruption(
                    third_attempt,
                )

                final_attempt_number = 4

                (
                    final_evidence,
                    final_finished_at,
                ) = assert_concurrent_recovery_completion(
                    started_at=fourth_started_at,
                    attempt_number=final_attempt_number,
                )

                history = read_attempt_history()

                assert [attempt["status"] for attempt in history] == [
                    "retry",
                    "interrupted",
                    "interrupted",
                    "succeeded",
                ]

                assert final_finished_at < (
                    context.recovery_started_at + timedelta(minutes=5)
                )

            final_history = read_attempt_history()

            recovery_dispatcher.reset_mock()

            recovery_clock.reset_mock()

            with pytest.raises(
                ExecutionSafetyError,
                match="execution_not_pending_recovery",
            ):
                recovery_service.complete_recovery(
                    execution_id=execution_identity,
                )

            recovery_clock.assert_not_called()

            assert recovery_dispatcher.mock_calls == []

            assert read_attempt_history() == final_history

            assert_persisted_success(
                evidence=final_evidence,
                finished_at=final_finished_at,
                attempt_number=final_attempt_number,
            )

            assert dispatcher.execute.call_count == 3

            dispatcher.verify_recovery.assert_not_called()

            assert engine.pool.checkedout() == 0

            return context

        def assert_recovery_not_eligible(
            execution_identity,
        ):
            recovery_dispatcher = Mock(
                spec=ActionDispatcher,
            )

            recovery_clock = Mock()

            recovery_service = ExecutionService(
                session_factory=create_session_factory(
                    engine,
                ),
                dispatcher=recovery_dispatcher,
                clock=recovery_clock,
            )

            with pytest.raises(
                ExecutionSafetyError,
                match="execution_not_pending_recovery",
            ) as captured:
                recovery_service.prepare_recovery(
                    execution_id=execution_identity,
                )

            assert captured.value.code == ("execution_not_pending_recovery")

            recovery_clock.assert_not_called()

            assert recovery_dispatcher.mock_calls == []

            assert engine.pool.checkedout() == 0

            with pytest.raises(
                ExecutionSafetyError,
                match="execution_not_pending_recovery",
            ) as captured:
                recovery_service.verify_recovery(
                    execution_id=execution_identity,
                )

            assert captured.value.code == ("execution_not_pending_recovery")

            recovery_clock.assert_not_called()

            assert recovery_dispatcher.mock_calls == []

            assert engine.pool.checkedout() == 0

        if scenario in interruption_scenarios:
            exception_type = (
                RuntimeError
                if scenario == "reset_dispatch_interrupted"
                else SQLAlchemyError
            )

            with pytest.raises(
                exception_type,
                match=expected_error,
            ):
                service.run(
                    attempt_id=attempt_id,
                    request=ExecutionRequest(
                        review_fingerprint=fingerprint,
                    ),
                    operator_id=operator_id,
                )

            assert dispatcher.execute.call_count == 3

            assert [
                invocation.args[0].action
                for invocation in dispatcher.execute.call_args_list
            ] == list(actions)

            dispatcher.get_fault_state.assert_called_once_with()

            dispatcher.collect_reset_evidence.assert_called_once_with(
                authorized_fault=fault,
                evaluation_time=evidence.evaluation_time,
            )

            expected_status, result_expected = interruption_scenarios[scenario]

            expected_results = list(diagnostics)

            if result_expected:
                expected_results.append(reset_result)

            def assert_interrupted_database_state():
                with session_scope(factory) as observer:
                    executions = observer.scalars(
                        select(RemediationExecution).where(
                            RemediationExecution.remediation_attempt_id == attempt_id
                        )
                    ).all()

                    assert len(executions) == 1

                    execution = executions[0]

                    assert execution.status == expected_status
                    assert execution.approval_id == approval_id
                    assert execution.review_fingerprint == fingerprint
                    assert execution.action_results == expected_results
                    assert execution.started_at == started_at
                    assert execution.verification_result is None

                    if expected_status == "pending_recovery":
                        assert execution.acknowledgement_received_at == (
                            evidence.evaluation_time + timedelta(seconds=2)
                        )

                        assert execution.finished_at is None
                        assert execution.error_code is None

                    elif expected_status == "blocked":
                        assert execution.acknowledgement_received_at is None
                        assert execution.finished_at == clock.return_value
                        assert execution.error_code == "fault_state_changed"

                    else:
                        assert execution.acknowledgement_received_at is None
                        assert execution.finished_at is None
                        assert execution.error_code is None

                    intent = observer.get(
                        RemediationResetIntent,
                        execution.id,
                    )

                    assert intent is not None
                    assert intent.execution_id == execution.id
                    assert intent.action_index == 2
                    assert intent.fault_instance_id == fault.instance_id
                    assert intent.fault_generation == fault.generation
                    assert intent.fault_mode == fault.mode
                    assert intent.fault_changed_at == fault.changed_at
                    assert intent.intended_at == evidence.evaluation_time
                    assert intent.scraped_at == evidence.scraped_at

                    for model, identity in authorization_rows:
                        unlocked_record = observer.scalar(
                            select(model)
                            .where(model.id == identity)
                            .with_for_update(nowait=True)
                        )

                        assert unlocked_record is not None

                    execution_identity = execution.id

                    observer.commit()

                    return execution_identity

            original_execution_id = assert_interrupted_database_state()

            replay_dispatcher = Mock(spec=ActionDispatcher)

            replay_service = ExecutionService(
                session_factory=factory,
                dispatcher=replay_dispatcher,
                clock=clock,
            )

            with pytest.raises(
                ExecutionConflictError,
                match="Remediation attempt already has an execution",
            ):
                replay_service.run(
                    attempt_id=attempt_id,
                    request=ExecutionRequest(
                        review_fingerprint=fingerprint,
                    ),
                    operator_id=operator_id,
                )

            replay_dispatcher.execute.assert_not_called()
            replay_dispatcher.get_fault_state.assert_not_called()
            replay_dispatcher.collect_reset_evidence.assert_not_called()
            replay_dispatcher.verify_recovery.assert_not_called()
            dispatcher.verify_recovery.assert_not_called()

            assert assert_interrupted_database_state() == original_execution_id

            assert dispatcher.execute.call_count == 3

            if scenario == "reset_result_commit_ack_lost":
                assert_durable_recovery_context(
                    original_execution_id,
                )

            else:
                assert_recovery_not_eligible(
                    original_execution_id,
                )

                assert assert_interrupted_database_state() == original_execution_id

            return

        execution_id = service.run(
            attempt_id=attempt_id,
            request=ExecutionRequest(
                review_fingerprint=fingerprint,
            ),
            operator_id=operator_id,
        )

        with session_scope(factory) as lock_probe:
            for model, identity in authorization_rows:
                unlocked_record = lock_probe.scalar(
                    select(model)
                    .where(model.id == identity)
                    .with_for_update(nowait=True)
                )

                assert unlocked_record is not None

            lock_probe.commit()

        dispatcher.get_fault_state.assert_called_once_with()

        if scenario in reset_outcomes:
            assert len(reset_http_requests) == 1

        else:
            assert reset_http_requests == []

        dispatcher.collect_reset_evidence.assert_called_once_with(
            authorized_fault=fault,
            evaluation_time=evidence.evaluation_time,
        )

        expected_actions = list(actions) if dispatch_expected else list(actions[:2])

        assert dispatcher.execute.call_count == len(
            expected_actions,
        )

        assert [
            invocation.args[0].action
            for invocation in dispatcher.execute.call_args_list
        ] == expected_actions

        if dispatch_expected:
            reset_invocation = dispatcher.execute.call_args_list[-1]

            assert reset_invocation.kwargs == {
                "evaluation_time": evidence.evaluation_time,
                "expected_fault": fault,
            }

        with session_scope(factory) as observer:
            execution = observer.get(
                RemediationExecution,
                execution_id,
            )

            assert execution is not None

            if scenario == "reset_acknowledged":
                expected_execution_status = "pending_recovery"

            elif scenario in reset_outcomes:
                expected_execution_status = reset_outcomes[scenario][0]

            else:
                expected_execution_status = "blocked"

            assert execution.status == expected_execution_status
            assert execution.remediation_attempt_id == attempt_id
            assert execution.approval_id == approval_id
            assert execution.operator_id == operator_id
            assert execution.review_fingerprint == fingerprint
            assert execution.fingerprint_version == 1
            assert execution.plan_snapshot == plan
            assert execution.changes_state is True
            assert execution.requires_approval is True
            assert started_at is not None
            assert execution.started_at == started_at
            assert execution.created_at <= execution.started_at

            if scenario == "reset_acknowledged":
                assert execution.acknowledgement_received_at == (
                    evidence.evaluation_time + timedelta(seconds=2)
                )

                assert execution.started_at <= execution.acknowledgement_received_at

                assert execution.finished_at is None

            else:
                assert execution.acknowledgement_received_at is None
                assert execution.started_at <= execution.finished_at
                assert execution.finished_at == clock.return_value

            assert execution.error_code == expected_error
            assert execution.verification_result is None

            dispatcher.verify_recovery.assert_not_called()

            if scenario == "post_commit_resolved_incident":
                persisted_incident = observer.get(
                    Incident,
                    incident_id,
                )

                assert persisted_incident is not None
                assert persisted_incident.status == "resolved"

            if dispatch_expected:
                expected_reset_result = reset_result

            else:
                expected_reset_result = {
                    "action": "reset_demo_fault",
                    "status": "blocked",
                    "error_code": expected_error,
                    "details": {
                        "service_name": "demo-api",
                    },
                }

            assert execution.action_results == [
                *diagnostics,
                expected_reset_result,
            ]

            intent = observer.get(
                RemediationResetIntent,
                execution_id,
            )

            if intent_expected:
                assert intent is not None
                assert intent.execution_id == execution_id
                assert intent.action_index == 2
                assert intent.fault_instance_id == fault.instance_id
                assert intent.fault_generation == fault.generation
                assert intent.fault_mode == fault.mode
                assert intent.fault_changed_at == fault.changed_at
                assert intent.evidence_evaluated_at == evidence.evaluation_time
                assert intent.scraped_at == evidence.scraped_at
                assert intent.intended_at == evidence.evaluation_time

                assert intent.evidence_snapshot == {
                    "target_instance": evidence.target_instance,
                    "minimum_sample_count": evidence.minimum_sample_count,
                    "availability": evidence.availability,
                    "request_rate": evidence.request_rate,
                    "error_rate_percent": evidence.error_rate_percent,
                    "p95_latency_seconds": evidence.p95_latency_seconds,
                }

            else:
                assert intent is None

        if scenario == "reset_acknowledged":
            healthy_since = observed_at + timedelta(seconds=60)

            with session_scope(factory) as observer:
                execution = observer.get(
                    RemediationExecution,
                    execution_id,
                )

                assert execution is not None
                assert execution.status == "pending_recovery"

                resolved_ids = IncidentRepository(observer).resolve_eligible_incidents(
                    service_name="demo-api",
                    healthy_since=healthy_since,
                )

                assert incident_id not in resolved_ids

                observer.rollback()

            with session_scope(factory) as observer:
                incident = observer.get(Incident, incident_id)

                assert incident is not None
                assert incident.status == "open"

            assert_durable_recovery_context(
                execution_id,
            )

            with session_scope(factory) as observer:
                execution = observer.get(
                    RemediationExecution,
                    execution_id,
                )

                assert execution is not None
                assert execution.status == "succeeded"

                resolved_ids = IncidentRepository(observer).resolve_eligible_incidents(
                    service_name="demo-api",
                    healthy_since=healthy_since,
                )

                assert incident_id in resolved_ids

                observer.commit()

            with session_scope(factory) as observer:
                incident = observer.get(Incident, incident_id)

                assert incident is not None
                assert incident.status == "resolved"
                assert incident.first_observed_at == observed_at
                assert incident.last_observed_at == observed_at

        else:
            assert_recovery_not_eligible(
                execution_id,
            )

    finally:
        try:
            with session_scope(factory) as session:
                incident = session.get(
                    Incident,
                    incident_id,
                )

                if incident is not None:
                    incident.status = "resolved"
                    session.commit()

        finally:
            engine.dispose()


def test_recovery_attempt_migration_lifecycle(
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

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
    )

    migration_settings = MigrationDatabaseSettings(
        _env_file=None,
    )

    migration_engine = create_engine(
        build_migration_database_url(
            migration_settings,
        ),
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": 5},
        hide_parameters=True,
    )

    app_engine = create_database_engine(settings)

    table_name = "remediation_recovery_attempts"

    schema = "opspilot"

    def assert_revision(expected_revision):
        with migration_engine.connect() as connection:
            revision = connection.execute(
                text("SELECT version_num FROM opspilot_migrations.alembic_version"),
            ).scalar_one()

            assert revision == expected_revision

    def assert_recovery_attempt_schema():
        inspector = inspect(migration_engine)

        assert inspector.has_table(
            table_name,
            schema=schema,
        ), "Recovery attempt migration has not created the table"

        columns = {
            column["name"]: column
            for column in inspector.get_columns(
                table_name,
                schema=schema,
            )
        }

        assert set(columns) == {
            "execution_id",
            "attempt_number",
            "claim_token",
            "status",
            "started_at",
            "lease_expires_at",
            "finished_at",
            "error_code",
        }

        nullable_columns = {
            name for name, column in columns.items() if column["nullable"]
        }

        assert nullable_columns == {
            "finished_at",
            "error_code",
        }

        assert str(columns["execution_id"]["type"]) == "UUID"
        assert str(columns["claim_token"]["type"]) == "UUID"

        assert str(columns["attempt_number"]["type"]) == "INTEGER"

        assert columns["status"]["type"].length == 30

        assert columns["error_code"]["type"].length == 50

        for column_name in (
            "started_at",
            "lease_expires_at",
            "finished_at",
        ):
            assert columns[column_name]["type"].timezone is True

        primary_key = inspector.get_pk_constraint(
            table_name,
            schema=schema,
        )

        assert primary_key["constrained_columns"] == [
            "execution_id",
            "attempt_number",
        ]

        foreign_keys = inspector.get_foreign_keys(
            table_name,
            schema=schema,
        )

        assert len(foreign_keys) == 1

        foreign_key = foreign_keys[0]

        assert foreign_key["constrained_columns"] == [
            "execution_id",
        ]

        assert foreign_key["referred_schema"] == schema

        assert foreign_key["referred_table"] == ("remediation_reset_intents")

        assert foreign_key["referred_columns"] == [
            "execution_id",
        ]

        assert foreign_key["options"]["ondelete"] == "RESTRICT"

        unique_constraints = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints(
                table_name,
                schema=schema,
            )
        }

        assert ("claim_token",) in unique_constraints

        indexes = {
            index["name"]: index
            for index in inspector.get_indexes(
                table_name,
                schema=schema,
            )
        }

        running_index = indexes["uq_recovery_attempts_running_execution"]

        assert running_index["unique"] is True

        assert running_index["column_names"] == [
            "execution_id",
        ]

        predicate = running_index["dialect_options"]["postgresql_where"]

        assert "status" in predicate
        assert "'running'" in predicate

        check_constraints = {
            constraint["name"]
            for constraint in inspector.get_check_constraints(
                table_name,
                schema=schema,
            )
        }

        assert check_constraints == {
            "ck_remediation_recovery_attempts_valid_attempt_number",
            "ck_remediation_recovery_attempts_valid_status",
            "ck_remediation_recovery_attempts_valid_timestamps",
            "ck_remediation_recovery_attempts_valid_error_code",
        }

    def read_attempt_history():
        table = RemediationRecoveryAttempt.__table__

        with app_engine.connect() as connection:
            return (
                connection.execute(
                    select(table).order_by(
                        table.c.execution_id,
                        table.c.attempt_number,
                    ),
                )
                .mappings()
                .all()
            )

    try:
        command.upgrade(config, "head")

        assert_recovery_attempt_schema()

        assert_revision("0009_recovery_attempts")

        original_history = read_attempt_history()

        command.upgrade(config, "head")

        assert_recovery_attempt_schema()

        assert_revision("0009_recovery_attempts")

        assert read_attempt_history() == original_history

        if original_history:
            with pytest.raises(DBAPIError) as captured:
                command.downgrade(
                    config,
                    "0008_execution_recovery",
                )

            assert captured.value.orig.sqlstate == "55000"

            assert "Cannot discard persisted recovery attempt records" in str(
                captured.value.orig
            )

            assert_revision("0009_recovery_attempts")

            assert_recovery_attempt_schema()

            assert read_attempt_history() == original_history

            return

        command.downgrade(
            config,
            "0008_execution_recovery",
        )

        assert_revision("0008_execution_recovery")

        inspector = inspect(migration_engine)

        assert not inspector.has_table(
            table_name,
            schema=schema,
        )

        assert inspector.has_table(
            "remediation_executions",
            schema=schema,
        )

        assert inspector.has_table(
            "remediation_reset_intents",
            schema=schema,
        )

        command.upgrade(config, "head")

        assert_revision("0009_recovery_attempts")

        assert_recovery_attempt_schema()

        assert read_attempt_history() == []

    finally:
        app_engine.dispose()
        migration_engine.dispose()


def _verify_recovery_attempt_constraints(
    *,
    engine,
    execution_identity,
    started_at,
):
    table = RemediationRecoveryAttempt.__table__

    finished_at = started_at + timedelta(seconds=5)

    lease_expires_at = started_at + timedelta(seconds=30)

    first_claim_token = uuid4()

    initial_values = {
        "execution_id": execution_identity,
        "attempt_number": 1,
        "claim_token": first_claim_token,
        "status": "running",
        "started_at": started_at,
        "lease_expires_at": lease_expires_at,
        "finished_at": None,
        "error_code": None,
    }

    def insert_attempt(connection, **overrides):
        values = {
            **initial_values,
            **overrides,
        }

        connection.execute(
            table.insert().values(**values),
        )

    def load_attempts(connection):
        return (
            connection.execute(
                select(table)
                .where(
                    table.c.execution_id == execution_identity,
                )
                .order_by(table.c.attempt_number),
            )
            .mappings()
            .all()
        )

    def assert_mutation_rejected(
        connection,
        statement,
    ):
        before = load_attempts(connection)

        with pytest.raises(DBAPIError) as captured:
            with connection.begin_nested():
                connection.execute(statement)

        assert captured.value.orig.sqlstate == "55000"

        assert load_attempts(connection) == before

    with engine.connect() as connection:
        assert load_attempts(connection) == []

        def assert_rejected(
            sqlstate,
            *,
            constraint_name=None,
            **overrides,
        ):
            before = load_attempts(connection)

            with pytest.raises(DBAPIError) as captured:
                with connection.begin_nested():
                    insert_attempt(
                        connection,
                        **overrides,
                    )

            assert captured.value.orig.sqlstate == sqlstate

            if constraint_name is not None:
                assert captured.value.orig.diag.constraint_name == constraint_name

            assert load_attempts(connection) == before

        invalid_cases = [
            (
                "valid_attempt_number",
                {"attempt_number": 0},
            ),
            (
                "valid_attempt_number",
                {"attempt_number": 6},
            ),
            (
                "valid_status",
                {
                    "status": "unknown",
                    "finished_at": finished_at,
                    "error_code": "unexpected_error",
                },
            ),
            (
                "valid_timestamps",
                {"lease_expires_at": started_at},
            ),
            (
                "valid_timestamps",
                {
                    "lease_expires_at": (started_at - timedelta(microseconds=1)),
                },
            ),
            (
                "valid_timestamps",
                {"finished_at": finished_at},
            ),
            (
                "valid_timestamps",
                {
                    "status": "retry",
                    "error_code": ("recovery_health_check_failed"),
                },
            ),
            (
                "valid_timestamps",
                {
                    "status": "retry",
                    "finished_at": (started_at - timedelta(microseconds=1)),
                    "error_code": ("recovery_health_check_failed"),
                },
            ),
            (
                "valid_error_code",
                {"error_code": "unexpected_error"},
            ),
            (
                "valid_error_code",
                {
                    "status": "retry",
                    "finished_at": finished_at,
                },
            ),
            (
                "valid_error_code",
                {
                    "status": "retry",
                    "finished_at": finished_at,
                    "error_code": "",
                },
            ),
            (
                "valid_error_code",
                {
                    "status": "retry",
                    "finished_at": finished_at,
                    "error_code": "INVALID_ERROR",
                },
            ),
            (
                "valid_error_code",
                {
                    "status": "retry",
                    "finished_at": finished_at,
                    "error_code": "invalid error",
                },
            ),
            (
                "valid_error_code",
                {
                    "status": "succeeded",
                    "finished_at": finished_at,
                    "error_code": "unexpected_error",
                },
            ),
        ]

        for constraint, overrides in invalid_cases:
            assert_rejected(
                "23514",
                constraint_name=(f"ck_remediation_recovery_attempts_{constraint}"),
                **overrides,
            )

        assert_rejected(
            "23503",
            execution_id=uuid4(),
        )

        insert_attempt(connection)

        first_attempt = load_attempts(connection)

        assert len(first_attempt) == 1

        assert dict(first_attempt[0]) == initial_values

        assert_rejected(
            "23505",
            constraint_name=("uq_recovery_attempts_running_execution"),
            attempt_number=2,
            claim_token=uuid4(),
        )

        assert_rejected(
            "23505",
            constraint_name=("pk_remediation_recovery_attempts"),
            claim_token=uuid4(),
            status="retry",
            finished_at=finished_at,
            error_code="recovery_health_check_failed",
        )

        assert_rejected(
            "23505",
            constraint_name=("uq_remediation_recovery_attempts_claim_token"),
            attempt_number=2,
            status="retry",
            finished_at=finished_at,
            error_code="recovery_health_check_failed",
        )

        result = connection.execute(
            table.update()
            .where(
                table.c.execution_id == execution_identity,
                table.c.attempt_number == 1,
                table.c.claim_token == first_claim_token,
            )
            .values(
                status="retry",
                finished_at=finished_at,
                error_code="recovery_health_check_failed",
            ),
        )

        assert result.rowcount == 1

        second_started_at = finished_at + timedelta(seconds=30)

        second_claim_token = uuid4()

        insert_attempt(
            connection,
            attempt_number=2,
            claim_token=second_claim_token,
            started_at=second_started_at,
            lease_expires_at=(second_started_at + timedelta(seconds=30)),
        )

        attempts = load_attempts(connection)

        assert len(attempts) == 2

        assert attempts[0]["attempt_number"] == 1

        assert attempts[0]["status"] == "retry"

        assert attempts[0]["finished_at"] == finished_at

        assert attempts[0]["error_code"] == ("recovery_health_check_failed")

        assert attempts[1]["attempt_number"] == 2

        assert attempts[1]["status"] == "running"

        assert attempts[1]["claim_token"] == (second_claim_token)

        assert attempts[1]["finished_at"] is None

        assert attempts[1]["error_code"] is None

        completed_attempt = table.update().where(
            table.c.execution_id == execution_identity,
            table.c.attempt_number == 1,
        )

        running_attempt = table.update().where(
            table.c.execution_id == execution_identity,
            table.c.attempt_number == 2,
        )

        completed_mutations = (
            completed_attempt.values(
                error_code="recovery_latency_elevated",
            ),
            completed_attempt.values(
                finished_at=finished_at + timedelta(seconds=1),
            ),
            completed_attempt.values(
                status="indeterminate",
                error_code="recovery_fault_state_changed",
            ),
            completed_attempt.values(
                status="succeeded",
                error_code=None,
            ),
            completed_attempt.values(
                status="running",
                finished_at=None,
                error_code=None,
            ),
            completed_attempt.values(
                status="retry",
            ),
        )

        for statement in completed_mutations:
            assert_mutation_rejected(
                connection,
                statement,
            )

        running_identity_changes = (
            {"execution_id": uuid4()},
            {"attempt_number": 3},
            {"claim_token": uuid4()},
            {
                "started_at": (second_started_at + timedelta(microseconds=1)),
            },
            {
                "lease_expires_at": (second_started_at + timedelta(seconds=31)),
            },
        )

        for changes in running_identity_changes:
            assert_mutation_rejected(
                connection,
                running_attempt.values(
                    status="retry",
                    finished_at=(second_started_at + timedelta(seconds=5)),
                    error_code="recovery_health_check_failed",
                    **changes,
                ),
            )

        assert_mutation_rejected(
            connection,
            running_attempt.values(
                status="running",
            ),
        )

        for attempt_number in (1, 2):
            assert_mutation_rejected(
                connection,
                table.delete().where(
                    table.c.execution_id == execution_identity,
                    table.c.attempt_number == attempt_number,
                ),
            )

        assert load_attempts(connection) == attempts

        connection.rollback()

    with engine.connect() as connection:
        assert load_attempts(connection) == []

    migration_settings = MigrationDatabaseSettings(
        _env_file=None,
    )

    migration_engine = create_engine(
        build_migration_database_url(
            migration_settings,
        ),
        poolclass=pool.NullPool,
        connect_args={
            "connect_timeout": 5,
            "options": "-csearch_path=pg_catalog",
        },
        hide_parameters=True,
    )

    try:
        with migration_engine.connect() as connection:
            insert_attempt(connection)

            assert_mutation_rejected(
                connection,
                text("TRUNCATE TABLE opspilot.remediation_recovery_attempts"),
            )

            recovery_migration = import_module(
                "migrations.versions.0009_recovery_attempts",
            )

            with pytest.raises(DBAPIError) as captured:
                with connection.begin_nested():
                    migration_context = MigrationContext.configure(
                        connection=connection,
                    )

                    with Operations.context(
                        migration_context,
                    ):
                        recovery_migration.downgrade()

            assert captured.value.orig.sqlstate == "55000"

            assert "Cannot discard persisted recovery attempt records" in str(
                captured.value.orig
            )

            assert inspect(connection).has_table(
                "remediation_recovery_attempts",
                schema="opspilot",
            )

            attempts = load_attempts(connection)

            assert len(attempts) == 1

            assert dict(attempts[0]) == initial_values

            assert (
                connection.execute(
                    text("SELECT version_num FROM opspilot_migrations.alembic_version"),
                ).scalar_one()
                == "0009_recovery_attempts"
            )

            connection.rollback()

    finally:
        migration_engine.dispose()

    with engine.connect() as connection:
        assert load_attempts(connection) == []

    assert engine.pool.checkedout() == 0


def test_dashboard_summary_postgres_aggregation(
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

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
    )

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    fixed_now = datetime.now(UTC).replace(
        hour=12,
        minute=0,
        second=0,
        microsecond=0,
    )

    clock = Mock(wraps=datetime)
    clock.now.return_value = fixed_now

    monkeypatch.setattr(dashboard, "datetime", clock)

    today = fixed_now.replace(hour=0)
    oldest_day = today - timedelta(days=6)

    try:
        with session_scope(factory) as session:
            baseline = dashboard.get_dashboard_summary(
                response=Response(),
                session=session,
            )

            service_name = f"dashboard-test-{uuid4().hex}"

            def create_incident(status, created_at):
                incident = Incident(
                    id=uuid4(),
                    title="Dashboard aggregation incident",
                    description="Synthetic aggregation verification",
                    service_name=service_name,
                    severity="high",
                    status=status,
                    created_at=created_at,
                )

                session.add(incident)
                session.flush()

                return incident

            create_incident(
                "resolved",
                oldest_day - timedelta(microseconds=1),
            )

            create_incident(
                "open",
                oldest_day - timedelta(days=2),
            )

            open_incident = create_incident(
                "open",
                oldest_day,
            )

            investigating_incident = create_incident(
                "investigating",
                oldest_day + timedelta(days=1),
            )

            resolved_incident = create_incident(
                "resolved",
                today - timedelta(microseconds=1),
            )

            create_incident("open", today)

            create_incident(
                "resolved",
                today + timedelta(hours=1),
            )

            create_incident(
                "resolved",
                today + timedelta(days=1),
            )

            def create_investigation(incident):
                investigation = Investigation(
                    id=uuid4(),
                    incident_id=incident.id,
                    model_name="openai/gpt-oss-20b",
                    status="completed",
                    incident_context={
                        "incident_id": str(incident.id),
                        "service_name": service_name,
                        "severity": incident.severity,
                        "title": incident.title,
                    },
                    report={
                        "status": "completed",
                        "summary": "Synthetic operational incident",
                        "hypotheses": [
                            {
                                "statement": "Requests are failing",
                                "confidence": "high",
                                "evidence_ids": ["E1"],
                            }
                        ],
                        "recommended_actions": [
                            "Inspect operational metrics",
                        ],
                        "limitations": [
                            "Synthetic evidence",
                        ],
                    },
                    evidence=[
                        {
                            "evidence_id": "E1",
                            "source": "prometheus",
                            "observed_at": fixed_now.isoformat(),
                            "summary": "error_rate_percent=100%",
                        }
                    ],
                    tool_calls_used=1,
                )

                session.add(investigation)
                session.flush()

                return investigation

            open_investigation = create_investigation(
                open_incident,
            )

            investigating = create_investigation(
                investigating_incident,
            )

            resolved_investigation = create_investigation(
                resolved_incident,
            )

            def create_attempt(
                investigation,
                *,
                requires_approval=True,
                decision=None,
            ):
                actions = [
                    "check_service_health",
                    "inspect_service_metrics",
                ]

                if requires_approval:
                    actions.append("reset_demo_fault")

                attempt = RemediationAttempt(
                    id=uuid4(),
                    investigation_id=investigation.id,
                    model_name="openai/gpt-oss-20b",
                    status="planned",
                    plan={
                        "summary": "Synthetic remediation proposal",
                        "actions": [
                            {
                                "action": action,
                                "target_service": "demo-api",
                                "reason": "Verify dashboard aggregation",
                                "evidence_ids": ["E1"],
                            }
                            for action in actions
                        ],
                        "limitations": [
                            "Integration testing only",
                        ],
                    },
                    risk_level=("medium" if requires_approval else "low"),
                    changes_state=requires_approval,
                    requires_approval=requires_approval,
                )

                session.add(attempt)
                session.flush()

                if decision is not None:
                    fingerprint = compute_review_fingerprint(
                        attempt=attempt,
                        investigation=investigation,
                    )

                    session.add(
                        RemediationApproval(
                            id=uuid4(),
                            remediation_attempt_id=attempt.id,
                            reviewer_id="dashboard-test",
                            decision=decision,
                            reason="Aggregation verification",
                            review_fingerprint=fingerprint,
                            fingerprint_version=1,
                        )
                    )

                    session.flush()

                return attempt

            create_attempt(open_investigation)
            create_attempt(investigating)

            create_attempt(resolved_investigation)

            create_attempt(
                open_investigation,
                decision="approved",
            )

            create_attempt(
                open_investigation,
                decision="rejected",
            )

            create_attempt(
                open_investigation,
                requires_approval=False,
            )

            session.add_all(
                [
                    RemediationAttempt(
                        id=uuid4(),
                        investigation_id=open_investigation.id,
                        model_name="openai/gpt-oss-20b",
                        status="abstained",
                        abstention={
                            "reason": "Insufficient evidence",
                        },
                    ),
                    RemediationAttempt(
                        id=uuid4(),
                        investigation_id=open_investigation.id,
                        model_name="openai/gpt-oss-20b",
                        status="failed",
                        error_code="planning_failed",
                    ),
                ]
            )

            session.flush()

            response = Response()

            summary = dashboard.get_dashboard_summary(
                response=response,
                session=session,
            )

            assert response.headers["cache-control"] == "no-store"

            assert summary.generated_at == fixed_now

            assert summary.active_incidents == baseline.active_incidents + 4

            assert summary.pending_approvals == baseline.pending_approvals + 2

            assert summary.active_recoveries == baseline.active_recoveries

            assert [point.date for point in summary.incident_activity] == [
                oldest_day.date() + timedelta(days=index) for index in range(7)
            ]

            activity_deltas = [
                current.count - previous.count
                for current, previous in zip(
                    summary.incident_activity,
                    baseline.incident_activity,
                    strict=True,
                )
            ]

            assert activity_deltas == [1, 1, 0, 0, 0, 1, 2]

            session.rollback()

    finally:
        engine.dispose()


def test_investigation_history_postgres_query(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
):
    settings, _ = postgres_infrastructure

    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", settings.host)
    monkeypatch.setenv("OPSPILOT_POSTGRES_PORT", str(settings.port))
    monkeypatch.setenv("OPSPILOT_POSTGRES_DATABASE", settings.database)
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        postgres_migrator_password,
    )

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
    )

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    first_incident_id = uuid4()
    second_incident_id = uuid4()

    try:
        with session_scope(factory) as session:
            latest_timestamp = session.execute(
                select(Investigation.created_at)
                .order_by(Investigation.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()

            now = datetime.now(UTC)

            if latest_timestamp is not None:
                now = max(now, latest_timestamp)

            now += timedelta(seconds=1)

            def create_incident(identifier, title):
                incident = Incident(
                    id=identifier,
                    title=title,
                    description="Synthetic history verification",
                    service_name=f"history-test-{identifier.hex}",
                    severity="critical",
                    status="open",
                    incident_kind="elevated_error_rate",
                    first_observed_at=now,
                    last_observed_at=now,
                    created_at=now,
                )

                session.add(incident)
                session.flush()

                return incident

            first_incident = create_incident(
                first_incident_id,
                "Investigation history incident A",
            )

            second_incident = create_incident(
                second_incident_id,
                "Investigation history incident B",
            )

            def create_investigation(incident, status, created_at):
                values = {
                    "id": uuid4(),
                    "incident_id": incident.id,
                    "model_name": "openai/gpt-oss-20b",
                    "status": status,
                    "created_at": created_at,
                    "incident_context": {
                        "incident_id": str(incident.id),
                        "service_name": incident.service_name,
                        "incident_kind": incident.incident_kind,
                        "severity": incident.severity,
                        "title": incident.title,
                        "first_observed_at": now.isoformat(),
                        "last_observed_at": now.isoformat(),
                    },
                }

                if status == "completed":
                    values.update(
                        report={
                            "status": "completed",
                            "summary": "Elevated error rate observed",
                            "hypotheses": [
                                {
                                    "statement": "Requests are failing",
                                    "confidence": "high",
                                    "evidence_ids": ["E1"],
                                }
                            ],
                            "recommended_actions": [
                                "Inspect operational metrics",
                            ],
                            "limitations": [
                                "Synthetic integration evidence",
                            ],
                        },
                        evidence=[
                            {
                                "evidence_id": "E1",
                                "source": "prometheus",
                                "observed_at": now.isoformat(),
                                "summary": "error_rate_percent=100%",
                            }
                        ],
                        tool_calls_used=1,
                    )
                elif status == "insufficient_evidence":
                    values.update(
                        report={
                            "status": "insufficient_evidence",
                            "summary": "Evidence unavailable",
                            "hypotheses": [],
                            "recommended_actions": [],
                            "limitations": ["Missing operational telemetry"],
                        },
                        evidence=[],
                        tool_calls_used=2,
                    )
                else:
                    values.update(
                        report=None,
                        evidence=[],
                        tool_calls_used=None,
                        error_code="provider_error",
                        error_stage="reason",
                    )

                investigation = Investigation(**values)

                session.add(investigation)
                session.flush()

                return investigation

            completed = create_investigation(
                first_incident,
                "completed",
                now,
            )

            insufficient = create_investigation(
                first_incident,
                "insufficient_evidence",
                now + timedelta(seconds=1),
            )

            failed = create_investigation(
                first_incident,
                "failed",
                now + timedelta(seconds=1),
            )

            unrelated = create_investigation(
                second_incident,
                "completed",
                now + timedelta(seconds=2),
            )

            expected_ids = [
                *sorted(
                    [insufficient.id, failed.id],
                    reverse=True,
                ),
                completed.id,
            ]

            response = Response()

            history = investigations.list_investigations(
                response=response,
                session=session,
                incident_id=first_incident.id,
            )

            assert response.headers["cache-control"] == "no-store"
            assert history.limit == 20
            assert history.offset == 0
            assert [item.id for item in history.items] == expected_ids

            assert {item.status for item in history.items} == {
                "completed",
                "insufficient_evidence",
                "failed",
            }

            for item in history.items:
                assert item.incident_id == first_incident.id
                assert item.incident_title == first_incident.title
                assert item.service_name == first_incident.service_name
                assert item.model_name == "openai/gpt-oss-20b"

                assert set(item.model_dump()) == {
                    "id",
                    "incident_id",
                    "incident_title",
                    "service_name",
                    "model_name",
                    "status",
                    "created_at",
                }

            print("PASS: Persisted summaries and deterministic ordering")

            global_history = investigations.list_investigations(
                response=Response(),
                session=session,
                limit=4,
            )

            assert [item.id for item in global_history.items] == [
                unrelated.id,
                *expected_ids,
            ]

            print("PASS: Global investigation history")

            for status, expected_id in (
                ("completed", completed.id),
                ("insufficient_evidence", insufficient.id),
                ("failed", failed.id),
            ):
                filtered = investigations.list_investigations(
                    response=Response(),
                    session=session,
                    incident_id=first_incident.id,
                    investigation_status=status,
                )

                assert [item.id for item in filtered.items] == [expected_id]

            print("PASS: Incident and outcome filters")

            for offset in (0, 2):
                page = investigations.list_investigations(
                    response=Response(),
                    session=session,
                    incident_id=first_incident.id,
                    limit=2,
                    offset=offset,
                )

                assert page.limit == 2
                assert page.offset == offset
                assert [item.id for item in page.items] == (
                    expected_ids[offset : offset + 2]
                )

            print("PASS: PostgreSQL pagination")

            for incident_id, offset in (
                (uuid4(), 0),
                (first_incident.id, 3),
            ):
                empty = investigations.list_investigations(
                    response=Response(),
                    session=session,
                    incident_id=incident_id,
                    offset=offset,
                )

                assert empty.items == []

            print("PASS: Empty investigation history")

            session.rollback()

        with session_scope(factory) as session:
            remaining = session.scalars(
                select(Investigation).where(
                    Investigation.incident_id.in_(
                        [first_incident_id, second_incident_id]
                    )
                )
            ).all()

            assert remaining == []

        print("PASS: Synthetic integration records rolled back")

    finally:
        engine.dispose()


def test_remediation_history_postgres_query(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
):
    settings, _ = postgres_infrastructure

    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", settings.host)
    monkeypatch.setenv("OPSPILOT_POSTGRES_PORT", str(settings.port))
    monkeypatch.setenv("OPSPILOT_POSTGRES_DATABASE", settings.database)
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        postgres_migrator_password,
    )

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
    )

    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    investigation_ids = [uuid4(), uuid4()]
    incident_ids = [uuid4(), uuid4()]

    try:
        with session_scope(factory) as session:
            latest_timestamp = session.execute(
                select(RemediationAttempt.created_at)
                .order_by(RemediationAttempt.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()

            now = datetime.now(UTC)

            if latest_timestamp is not None:
                now = max(now, latest_timestamp)

            now += timedelta(seconds=1)

            def create_investigation(index, service_name):
                incident = Incident(
                    id=incident_ids[index],
                    title=f"Remediation history incident {index + 1}",
                    description="Synthetic remediation history verification",
                    service_name=service_name,
                    severity="critical",
                    status="resolved",
                    incident_kind="elevated_error_rate",
                    first_observed_at=now,
                    last_observed_at=now,
                    created_at=now,
                )

                session.add(incident)
                session.flush()

                investigation = Investigation(
                    id=investigation_ids[index],
                    incident_id=incident.id,
                    model_name="openai/gpt-oss-20b",
                    status="completed",
                    incident_context={
                        "incident_id": str(incident.id),
                        "service_name": incident.service_name,
                        "incident_kind": incident.incident_kind,
                        "severity": incident.severity,
                        "title": incident.title,
                        "first_observed_at": now.isoformat(),
                        "last_observed_at": now.isoformat(),
                    },
                    report={
                        "status": "completed",
                        "summary": "Elevated error rate observed",
                        "hypotheses": [
                            {
                                "statement": "Requests are failing",
                                "confidence": "high",
                                "evidence_ids": ["E1"],
                            }
                        ],
                        "recommended_actions": [
                            "Inspect operational metrics",
                        ],
                        "limitations": [
                            "Synthetic integration evidence",
                        ],
                    },
                    evidence=[
                        {
                            "evidence_id": "E1",
                            "source": "prometheus",
                            "observed_at": now.isoformat(),
                            "summary": "error_rate_percent=100%",
                        }
                    ],
                    tool_calls_used=1,
                    created_at=now,
                )

                session.add(investigation)
                session.flush()

                return incident, investigation

            first_incident, first_investigation = create_investigation(
                0,
                "demo-api",
            )

            second_incident, second_investigation = create_investigation(
                1,
                f"history-test-{incident_ids[1].hex}",
            )

            def create_attempt(
                investigation,
                status,
                created_at,
                requires_approval=False,
            ):
                values = {
                    "id": uuid4(),
                    "investigation_id": investigation.id,
                    "model_name": "openai/gpt-oss-20b",
                    "status": status,
                    "created_at": created_at,
                }

                if status == "planned":
                    actions = [
                        "check_service_health",
                        "inspect_service_metrics",
                    ]

                    if requires_approval:
                        actions.append("reset_demo_fault")

                    values.update(
                        plan={
                            "summary": "Synthetic remediation proposal",
                            "actions": [
                                {
                                    "action": action,
                                    "target_service": "demo-api",
                                    "reason": "Verify operational health",
                                    "evidence_ids": ["E1"],
                                }
                                for action in actions
                            ],
                            "limitations": [
                                "Integration testing only",
                            ],
                        },
                        risk_level=("medium" if requires_approval else "low"),
                        changes_state=requires_approval,
                        requires_approval=requires_approval,
                    )

                elif status == "abstained":
                    values.update(
                        abstention={
                            "summary": "No safe remediation proposed",
                            "limitations": [
                                "Insufficient operational evidence",
                            ],
                        },
                    )

                else:
                    values.update(
                        error_code="planning_failed",
                    )

                attempt = RemediationAttempt(**values)

                session.add(attempt)
                session.flush()

                return attempt

            diagnostic = create_attempt(
                first_investigation,
                "planned",
                now,
            )

            state_changing = create_attempt(
                first_investigation,
                "planned",
                now + timedelta(seconds=1),
                requires_approval=True,
            )

            abstained = create_attempt(
                first_investigation,
                "abstained",
                now + timedelta(seconds=2),
            )

            failed = create_attempt(
                first_investigation,
                "failed",
                now + timedelta(seconds=2),
            )

            unrelated = create_attempt(
                second_investigation,
                "failed",
                now + timedelta(seconds=3),
            )

            expected_ids = [
                *sorted(
                    [abstained.id, failed.id],
                    reverse=True,
                ),
                state_changing.id,
                diagnostic.id,
            ]

            response = Response()

            history = remediation.list_remediation_attempts(
                response=response,
                session=session,
                investigation_id=first_investigation.id,
            )

            assert response.headers["cache-control"] == "no-store"
            assert history.limit == 20
            assert history.offset == 0
            assert [item.id for item in history.items] == expected_ids

            for item in history.items:
                assert item.investigation_id == first_investigation.id
                assert item.incident_id == first_incident.id
                assert item.incident_title == first_incident.title
                assert item.service_name == first_incident.service_name
                assert item.model_name == "openai/gpt-oss-20b"

                assert set(item.model_dump()) == {
                    "id",
                    "investigation_id",
                    "incident_id",
                    "incident_title",
                    "service_name",
                    "model_name",
                    "status",
                    "risk_level",
                    "changes_state",
                    "requires_approval",
                    "created_at",
                }

            print("PASS: Three-table history query and serialization")

            by_id = {item.id: item for item in history.items}

            for attempt, expected in (
                (diagnostic, ("low", False, False)),
                (state_changing, ("medium", True, True)),
                (abstained, (None, None, None)),
                (failed, (None, None, None)),
            ):
                item = by_id[attempt.id]

                assert item.status == attempt.status
                assert item.created_at == attempt.created_at

                assert (
                    item.risk_level,
                    item.changes_state,
                    item.requires_approval,
                ) == expected

            print("PASS: Planning outcomes and risk classifications")

            global_history = remediation.list_remediation_attempts(
                response=Response(),
                session=session,
                limit=5,
            )

            assert [item.id for item in global_history.items] == [
                unrelated.id,
                *expected_ids,
            ]

            assert global_history.items[0].incident_id == second_incident.id
            assert global_history.items[0].incident_title == second_incident.title
            assert global_history.items[0].service_name == second_incident.service_name

            print("PASS: Global history and deterministic ordering")

            for status, expected in (
                ("planned", [state_changing.id, diagnostic.id]),
                ("abstained", [abstained.id]),
                ("failed", [failed.id]),
            ):
                filtered = remediation.list_remediation_attempts(
                    response=Response(),
                    session=session,
                    investigation_id=first_investigation.id,
                    remediation_status=status,
                )

                assert [item.id for item in filtered.items] == expected

            print("PASS: Investigation and outcome filters")

            for offset in (0, 2):
                page = remediation.list_remediation_attempts(
                    response=Response(),
                    session=session,
                    investigation_id=first_investigation.id,
                    limit=2,
                    offset=offset,
                )

                assert page.limit == 2
                assert page.offset == offset
                assert [item.id for item in page.items] == (
                    expected_ids[offset : offset + 2]
                )

            print("PASS: PostgreSQL pagination")

            for investigation_id, offset in (
                (uuid4(), 0),
                (first_investigation.id, 4),
            ):
                empty = remediation.list_remediation_attempts(
                    response=Response(),
                    session=session,
                    investigation_id=investigation_id,
                    offset=offset,
                )

                assert empty.items == []

            print("PASS: Empty remediation history")

            session.rollback()

        with session_scope(factory) as session:
            remaining = session.scalars(
                select(RemediationAttempt).where(
                    RemediationAttempt.investigation_id.in_(investigation_ids)
                )
            ).all()

            assert remaining == []

        print("PASS: Synthetic integration records rolled back")

    finally:
        engine.dispose()


@pytest.mark.parametrize("initial_status", ["open", "investigating"])
def test_incident_resolution_postgres_lifecycle(
    postgres_infrastructure,
    postgres_migrator_password,
    monkeypatch,
    initial_status,
):
    settings, _ = postgres_infrastructure

    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", settings.host)
    monkeypatch.setenv("OPSPILOT_POSTGRES_PORT", str(settings.port))
    monkeypatch.setenv("OPSPILOT_POSTGRES_DATABASE", settings.database)
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        postgres_migrator_password,
    )

    config = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))
    command.upgrade(config, "head")

    engine = create_database_engine(settings)
    factory = create_session_factory(engine)

    service_name = f"resolution-test-{uuid4().hex}"

    observed_at = datetime.now(UTC).replace(microsecond=0)
    healthy_since = observed_at + timedelta(seconds=60)
    recurrence_at = healthy_since + timedelta(seconds=120)

    snapshot = OperationalMetricsSnapshot(
        service_name=service_name,
        evaluation_time=observed_at.timestamp(),
        availability=1.0,
        request_rate=4.0,
        error_rate_percent=0.0,
        p95_latency_seconds=1.475,
        unavailable={},
    )

    detector = IncidentDetector()

    try:
        with session_scope(factory) as session:
            repository = IncidentRepository(session)

            (incident_id,) = repository.persist_detection(
                detector.detect(snapshot),
            )

            incident = session.get(Incident, incident_id)
            assert incident is not None

            incident.status = initial_status

            historical_description = incident.description

            protected_records = [
                Incident(
                    id=uuid4(),
                    title="Unrelated service incident",
                    service_name=f"{service_name}-other",
                    severity="critical",
                    status="open",
                    incident_kind="high_latency",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                ),
                Incident(
                    id=uuid4(),
                    title="Manual incident",
                    service_name=service_name,
                    severity="high",
                    status="open",
                ),
                Incident(
                    id=uuid4(),
                    title="Recent error-rate incident",
                    service_name=service_name,
                    severity="critical",
                    status="open",
                    incident_kind="elevated_error_rate",
                    first_observed_at=healthy_since,
                    last_observed_at=healthy_since,
                ),
                Incident(
                    id=uuid4(),
                    title="Unsupported incident kind",
                    service_name=service_name,
                    severity="high",
                    status="open",
                    incident_kind="custom_incident",
                    first_observed_at=observed_at,
                    last_observed_at=observed_at,
                ),
            ]

            protected_ids = [record.id for record in protected_records]

            session.add_all(protected_records)
            session.commit()

        with session_scope(factory) as session:
            repository = IncidentRepository(session)

            assert repository.resolve_eligible_incidents(
                service_name=service_name,
                healthy_since=healthy_since,
            ) == (incident_id,)

            session.rollback()

        with session_scope(factory) as session:
            incident = session.get(Incident, incident_id)

            assert incident is not None
            assert incident.status == initial_status

        with session_scope(factory) as session:
            repository = IncidentRepository(session)

            assert repository.resolve_eligible_incidents(
                service_name=service_name,
                healthy_since=healthy_since,
            ) == (incident_id,)

            session.commit()

        with session_scope(factory) as session:
            incident = session.get(Incident, incident_id)

            assert incident is not None
            assert incident.status == "resolved"
            assert incident.first_observed_at == observed_at
            assert incident.last_observed_at == observed_at
            assert incident.description == historical_description
            assert incident.severity == "critical"

            for protected_id in protected_ids:
                protected = session.get(Incident, protected_id)

                assert protected is not None
                assert protected.status == "open"

            repository = IncidentRepository(session)

            assert (
                repository.resolve_eligible_incidents(
                    service_name=service_name,
                    healthy_since=healthy_since,
                )
                == ()
            )

            recurrent_detection = detector.detect(
                replace(
                    snapshot,
                    evaluation_time=recurrence_at.timestamp(),
                )
            )

            (new_incident_id,) = repository.persist_detection(
                recurrent_detection,
            )

            assert new_incident_id != incident_id

            session.commit()

        with session_scope(factory) as session:
            historical = session.get(Incident, incident_id)
            recurrent = session.get(Incident, new_incident_id)

            assert historical is not None
            assert historical.status == "resolved"
            assert historical.first_observed_at == observed_at
            assert historical.last_observed_at == observed_at

            assert recurrent is not None
            assert recurrent.status == "open"
            assert recurrent.incident_kind == "high_latency"
            assert recurrent.first_observed_at == recurrence_at
            assert recurrent.last_observed_at == recurrence_at

            assert IncidentRepository(session).persist_detection(
                recurrent_detection,
            ) == (new_incident_id,)

            session.commit()

    finally:
        engine.dispose()


def _verify_incident_resolution_concurrency(
    *,
    factory,
    incident_id,
    attempt_id,
    fingerprint,
    operator_id,
    observed_at,
    scenario,
):
    healthy_since = observed_at + timedelta(seconds=60)

    resolution_first = scenario == "resolution_before_reservation"

    first_ready = Event()
    second_ready = Event()
    release_first = Event()

    backend_pids = {}

    def resolve(session):
        return IncidentRepository(session).resolve_eligible_incidents(
            service_name="demo-api",
            healthy_since=healthy_since,
        )

    def reserve(session):
        (
            attempt,
            investigation,
            incident,
            approval,
        ) = ExecutionService._load_authorization_records(
            session,
            attempt_id,
        )

        validate_execution_eligibility(
            incident=incident,
            investigation=investigation,
            attempt=attempt,
            approval=approval,
            review_fingerprint=fingerprint,
        )

        assert approval is not None

        repository = ExecutionRepository(session)

        execution_id = repository.reserve(
            attempt=attempt,
            approval_id=approval.id,
            operator_id=operator_id,
            review_fingerprint=fingerprint,
        )

        if scenario == "resolution_after_running_reservation":
            execution = session.get(
                RemediationExecution,
                execution_id,
            )

            assert execution is not None

            repository.claim(
                execution_id,
                started_at=execution.created_at + timedelta(seconds=1),
            )

        return execution_id

    first_operation = resolve if resolution_first else reserve
    second_operation = reserve if resolution_first else resolve

    def first_worker():
        with session_scope(factory) as session:
            session.execute(text("SET LOCAL statement_timeout = '20s'"))

            backend_pids["first"] = session.scalar(text("SELECT pg_backend_pid()"))

            result = first_operation(session)

            first_ready.set()

            assert release_first.wait(timeout=25)

            session.commit()

            return result

    def second_worker():
        with session_scope(factory) as session:
            session.execute(text("SET LOCAL statement_timeout = '20s'"))

            backend_pids["second"] = session.scalar(text("SELECT pg_backend_pid()"))

            second_ready.set()

            try:
                result = second_operation(session)

            except ExecutionSafetyError as error:
                session.rollback()

                return "rejected", error.code

            session.commit()

            return "completed", result

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(first_worker)

        try:
            assert first_ready.wait(timeout=10)

            second_future = executor.submit(second_worker)

            assert second_ready.wait(timeout=10)

            assert backend_pids["first"] != backend_pids["second"]

            blocked = False
            deadline = monotonic() + 8

            with session_scope(factory) as observer:
                while monotonic() < deadline:
                    blocked = observer.scalar(
                        text("SELECT :first_pid = ANY(pg_blocking_pids(:second_pid))"),
                        {
                            "first_pid": backend_pids["first"],
                            "second_pid": backend_pids["second"],
                        },
                    )

                    if blocked:
                        break

                    sleep(0.05)

            assert blocked, "Second transaction did not wait for the incident lock"

            assert not second_future.done()

        finally:
            release_first.set()

        first_result = first_future.result(timeout=25)

        second_outcome, second_result = second_future.result(timeout=25)

    with session_scope(factory) as session:
        incident = session.get(Incident, incident_id)

        assert incident is not None

        executions = session.scalars(
            select(RemediationExecution).where(
                RemediationExecution.remediation_attempt_id == attempt_id
            )
        ).all()

        if resolution_first:
            assert incident_id in first_result
            assert second_outcome == "rejected"
            assert second_result == "incident_not_active"
            assert incident.status == "resolved"
            assert executions == []

        else:
            assert second_outcome == "completed"
            assert incident_id not in second_result
            assert incident.status == "open"

            assert len(executions) == 1

            execution = executions[0]

            assert execution.id == first_result

            expected_status = (
                "running"
                if scenario == "resolution_after_running_reservation"
                else "pending"
            )

            assert execution.status == expected_status

            assert execution.review_fingerprint == fingerprint

        assert incident.first_observed_at == observed_at
        assert incident.last_observed_at == observed_at

    if resolution_first:
        dispatcher = Mock(spec=ActionDispatcher)

        service = ExecutionService(
            session_factory=factory,
            dispatcher=dispatcher,
            clock=lambda: datetime.now(UTC),
        )

        with pytest.raises(
            ExecutionSafetyError,
            match="incident_not_active",
        ):
            service.run(
                attempt_id=attempt_id,
                request=ExecutionRequest(
                    review_fingerprint=fingerprint,
                ),
                operator_id=operator_id,
            )

        assert dispatcher.mock_calls == []
