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
