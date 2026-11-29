from sqlalchemy.engine import URL, Engine

from app.core.database_config import DatabaseSettings


def build_database_url(settings: DatabaseSettings) -> URL:
    raise NotImplementedError


def create_database_engine(settings: DatabaseSettings) -> Engine:
    raise NotImplementedError
