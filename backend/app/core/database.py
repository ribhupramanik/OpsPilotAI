from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.database_config import DatabaseSettings


def build_database_url(settings: DatabaseSettings) -> URL:
    return URL.create(
        drivername="postgresql+psycopg",
        username=settings.username,
        password=settings.app_password.get_secret_value(),
        host=settings.host,
        port=settings.port,
        database=settings.database,
    )


def create_database_engine(settings: DatabaseSettings) -> Engine:
    return create_engine(
        build_database_url(settings),
        pool_size=5,
        max_overflow=2,
        pool_timeout=5,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={"connect_timeout": 5},
        echo=False,
        hide_parameters=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )


@contextmanager
def session_scope(
    factory: sessionmaker[Session],
) -> Iterator[Session]:
    session = factory()

    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
