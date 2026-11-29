from unittest.mock import Mock, call

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core import database
from app.core.database_config import DatabaseSettings


@pytest.fixture
def database_settings(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_HOST",
        "127.0.0.1",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_PORT",
        "5433",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_DATABASE",
        "opspilot",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_USERNAME",
        "opspilot_app",
    )
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-application-password",
    )

    return DatabaseSettings(_env_file=None)


def test_build_database_url(database_settings):
    url = database.build_database_url(database_settings)

    assert isinstance(url, URL)
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "127.0.0.1"
    assert url.port == 5433
    assert url.database == "opspilot"
    assert url.username == "opspilot_app"
    assert url.password == "test-application-password"


def test_database_url_supports_docker_configuration(
    monkeypatch,
    database_settings,
):
    monkeypatch.setenv("OPSPILOT_POSTGRES_HOST", "postgres")
    monkeypatch.setenv("OPSPILOT_POSTGRES_PORT", "5432")

    settings = DatabaseSettings(_env_file=None)

    url = database.build_database_url(settings)

    assert url.host == "postgres"
    assert url.port == 5432
    assert url.username == "opspilot_app"


def test_database_url_preserves_special_password_characters(
    monkeypatch,
    database_settings,
):
    password = "test@password:/?#%+"

    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        password,
    )

    settings = DatabaseSettings(_env_file=None)

    url = database.build_database_url(settings)

    assert url.password == password
    assert url.host == "127.0.0.1"
    assert url.database == "opspilot"


def test_database_url_masks_password(database_settings):
    url = database.build_database_url(database_settings)

    password = database_settings.app_password.get_secret_value()

    assert password not in str(url)
    assert password not in repr(url)
    assert "***" in str(url)


def test_create_database_engine(database_settings):
    engine = database.create_database_engine(database_settings)

    try:
        assert isinstance(engine, Engine)
        assert engine.dialect.name == "postgresql"
        assert engine.dialect.driver == "psycopg"
        assert engine.url.username == "opspilot_app"
        assert isinstance(engine.pool, QueuePool)
    finally:
        engine.dispose()


def test_database_engine_connection_pool(database_settings):
    engine = database.create_database_engine(database_settings)

    try:
        assert engine.pool.size() == 5
        assert engine.pool.timeout() == 5
        assert engine.pool.checkedout() == 0
    finally:
        engine.dispose()


def test_database_engine_configuration(
    monkeypatch,
    database_settings,
):
    expected_engine = Mock(spec=Engine)
    create_engine_mock = Mock(return_value=expected_engine)

    monkeypatch.setattr(
        database,
        "create_engine",
        create_engine_mock,
        raising=False,
    )

    engine = database.create_database_engine(database_settings)

    assert engine is expected_engine

    create_engine_mock.assert_called_once_with(
        database.build_database_url(database_settings),
        pool_size=5,
        max_overflow=2,
        pool_timeout=5,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={"connect_timeout": 5},
        echo=False,
        hide_parameters=True,
    )


def test_database_engine_does_not_connect_on_creation(
    monkeypatch,
    database_settings,
):
    connect_mock = Mock(
        side_effect=AssertionError("Database connection should not be opened")
    )

    monkeypatch.setattr(
        psycopg,
        "connect",
        connect_mock,
    )

    engine = database.create_database_engine(database_settings)

    try:
        connect_mock.assert_not_called()
    finally:
        engine.dispose()


def test_create_session_factory(database_settings):
    engine = database.create_database_engine(database_settings)

    try:
        factory = database.create_session_factory(engine)

        assert isinstance(factory, sessionmaker)

        with factory() as first_session, factory() as second_session:
            assert isinstance(first_session, Session)
            assert first_session.get_bind() is engine
            assert first_session.autoflush is False
            assert first_session.expire_on_commit is False
            assert first_session is not second_session
            assert engine.pool.checkedout() == 0
    finally:
        engine.dispose()


def test_session_scope_closes_session_on_success():
    session = Mock(spec=Session)
    factory = Mock(return_value=session)

    with database.session_scope(factory) as active_session:
        assert active_session is session

    factory.assert_called_once_with()
    session.close.assert_called_once_with()
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


def test_session_scope_rolls_back_and_closes_on_exception():
    session = Mock(spec=Session)
    factory = Mock(return_value=session)

    error = ValueError("Database operation failed")

    with pytest.raises(ValueError) as exc_info:
        with database.session_scope(factory):
            raise error

    assert exc_info.value is error

    factory.assert_called_once_with()
    session.commit.assert_not_called()

    assert session.method_calls == [
        call.rollback(),
        call.close(),
    ]


def test_session_scope_requires_explicit_commit():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE session_probe "
                    "(id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
                )
            )

        factory = database.create_session_factory(engine)

        with database.session_scope(factory) as session:
            session.execute(
                text("INSERT INTO session_probe (value) VALUES ('uncommitted')")
            )

        with engine.connect() as connection:
            count = connection.execute(
                text("SELECT COUNT(*) FROM session_probe")
            ).scalar_one()

            assert count == 0

        with database.session_scope(factory) as session:
            session.execute(
                text("INSERT INTO session_probe (value) VALUES ('committed')")
            )

            session.commit()

        with engine.connect() as connection:
            value = connection.execute(
                text("SELECT value FROM session_probe")
            ).scalar_one()

            assert value == "committed"
    finally:
        engine.dispose()
