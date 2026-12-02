from io import StringIO

from alembic import command
from alembic.config import Config

from app.core.config import PROJECT_ROOT


def test_alembic_configuration_contains_no_database_url():
    config = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))

    assert config.get_main_option("sqlalchemy.url") is None


def test_alembic_offline_version_table_generation(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_MIGRATOR_PASSWORD",
        "",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "",
    )

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PASSWORD",
        "",
    )

    output = StringIO()

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
        output_buffer=output,
    )

    command.ensure_version(config, sql=True)

    generated_sql = output.getvalue()

    assert "CREATE TABLE opspilot_migrations.alembic_version" in generated_sql

    assert "version_num" in generated_sql


def test_initial_incident_migration_upgrade_sql():
    output = StringIO()

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
        output_buffer=output,
    )

    command.upgrade(
        config,
        "0001_create_incidents",
        sql=True,
    )

    generated_sql = output.getvalue()

    assert "CREATE TABLE opspilot.incidents" in generated_sql
    assert "pk_incidents" in generated_sql
    assert "ck_incidents_valid_severity" in generated_sql
    assert "ck_incidents_valid_status" in generated_sql
    assert "ix_incidents_service_name_status" in generated_sql
    assert "ix_incidents_created_at" in generated_sql


def test_initial_incident_migration_downgrade_sql():
    output = StringIO()

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
        output_buffer=output,
    )

    command.downgrade(
        config,
        "0001_create_incidents:base",
        sql=True,
    )

    generated_sql = output.getvalue()

    assert "DROP TABLE opspilot.incidents" in generated_sql
    assert "DROP INDEX" in generated_sql
    assert "ix_incidents_service_name_status" in generated_sql
    assert "ix_incidents_created_at" in generated_sql


def test_incident_observation_migration_upgrade_sql():
    output = StringIO()

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
        output_buffer=output,
    )

    command.upgrade(
        config,
        "0001_create_incidents:0002_incident_observations",
        sql=True,
    )

    generated_sql = output.getvalue()

    assert "ALTER TABLE opspilot.incidents ADD COLUMN incident_kind" in generated_sql

    assert (
        "ALTER TABLE opspilot.incidents ADD COLUMN first_observed_at" in generated_sql
    )

    assert "ALTER TABLE opspilot.incidents ADD COLUMN last_observed_at" in generated_sql

    assert "ck_incidents_valid_observations" in generated_sql

    assert "CREATE UNIQUE INDEX uq_incidents_active_service_kind" in generated_sql

    assert (
        "incident_kind IS NOT NULL "
        "AND status IN ('open', 'investigating')" in generated_sql
    )

    assert "CREATE TABLE opspilot.incidents" not in generated_sql


def test_incident_observation_migration_downgrade_sql():
    output = StringIO()

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
        output_buffer=output,
    )

    command.downgrade(
        config,
        "0002_incident_observations:0001_create_incidents",
        sql=True,
    )

    generated_sql = output.getvalue()

    assert "DROP INDEX" in generated_sql

    assert "uq_incidents_active_service_kind" in generated_sql

    assert "DROP CONSTRAINT ck_incidents_valid_observations" in generated_sql

    assert "DROP COLUMN last_observed_at" in generated_sql
    assert "DROP COLUMN first_observed_at" in generated_sql
    assert "DROP COLUMN incident_kind" in generated_sql

    assert "DROP TABLE opspilot.incidents" not in generated_sql


def test_investigation_migration_upgrade_sql():
    output = StringIO()

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
        output_buffer=output,
    )

    command.upgrade(
        config,
        "0002_incident_observations:0003_create_investigations",
        sql=True,
    )

    generated_sql = output.getvalue()

    assert "CREATE TABLE opspilot.investigations" in generated_sql

    assert "JSONB" in generated_sql

    assert "fk_investigations_incident_id_incidents" in generated_sql

    assert "REFERENCES opspilot.incidents" in generated_sql

    assert "ON DELETE RESTRICT" in generated_sql

    assert "ck_investigations_valid_outcome" in generated_sql

    assert "ck_investigations_valid_tool_count" in generated_sql

    assert "ck_investigations_valid_json_structure" in generated_sql

    assert "ck_investigations_completed_requires_evidence" in generated_sql

    assert "CREATE INDEX ix_investigations_incident_id_created_at" in generated_sql

    assert "DROP TABLE opspilot.incidents" not in generated_sql


def test_investigation_migration_downgrade_sql():
    output = StringIO()

    config = Config(
        str(PROJECT_ROOT / "backend" / "alembic.ini"),
        output_buffer=output,
    )

    command.downgrade(
        config,
        "0003_create_investigations:0002_incident_observations",
        sql=True,
    )

    generated_sql = output.getvalue()

    assert "DROP TABLE opspilot.investigations" in generated_sql

    assert "ix_investigations_incident_id_created_at" in generated_sql

    assert "DROP TABLE opspilot.incidents" not in generated_sql
