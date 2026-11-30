from alembic import context
from sqlalchemy import create_engine, pool

from app.core.migration_config import (
    MigrationDatabaseSettings,
    build_migration_database_url,
)
from app.models.base import Base

target_metadata = Base.metadata

VERSION_TABLE_SCHEMA = "opspilot_migrations"


def include_name(name, type_, parent_names):
    if type_ == "schema":
        return name == "opspilot"

    return True


def run_migrations_offline() -> None:
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table="alembic_version",
        version_table_schema=VERSION_TABLE_SCHEMA,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    settings = MigrationDatabaseSettings()

    engine = create_engine(
        build_migration_database_url(settings),
        poolclass=pool.NullPool,
        connect_args={
            "connect_timeout": 5,
            "options": "-csearch_path=pg_catalog",
        },
        echo=False,
        hide_parameters=True,
    )

    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                include_schemas=True,
                include_name=include_name,
                compare_type=True,
                version_table="alembic_version",
                version_table_schema=VERSION_TABLE_SCHEMA,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
