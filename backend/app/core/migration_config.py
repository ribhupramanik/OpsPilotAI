from pydantic_settings import BaseSettings
from sqlalchemy.engine import URL


class MigrationDatabaseSettings(BaseSettings):
    pass


def build_migration_database_url(
    settings: MigrationDatabaseSettings,
) -> URL:
    raise NotImplementedError
