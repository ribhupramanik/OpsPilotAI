import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.engine import Engine

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.database import (
    create_database_engine,
    create_session_factory,
)
from app.core.database_config import DatabaseSettings
from app.core.logging import configure_logging
from app.middleware.http_logging import HTTPLoggingMiddleware
from app.middleware.request_id import RequestIDMiddleware


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = application.state.settings
    database_settings = application.state.database_settings

    configure_logging(settings.log_level)

    logger = logging.getLogger("opspilot.application")

    engine: Engine | None = None
    started = False

    application.state.session_factory = None

    try:
        if database_settings is None and settings.database_enabled:
            database_settings = DatabaseSettings()

        if database_settings is not None:
            engine = create_database_engine(database_settings)

            application.state.session_factory = create_session_factory(engine)

        logger.info(
            "Application started",
            extra={"event": "application_started"},
        )

        started = True

        yield
    finally:
        application.state.session_factory = None

        try:
            if engine is not None:
                engine.dispose()

            if started:
                logger.info(
                    "Application stopped",
                    extra={"event": "application_stopped"},
                )
        finally:
            parent_logger = logging.getLogger("opspilot")

            for handler in parent_logger.handlers[:]:
                parent_logger.removeHandler(handler)
                handler.close()


def create_app(
    settings: Settings | None = None,
    *,
    database_settings: DatabaseSettings | None = None,
) -> FastAPI:
    if settings is None:
        settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        description="Agentic incident investigation and remediation system",
        version=settings.app_version,
        debug=settings.debug,
        lifespan=lifespan,
    )

    application.state.settings = settings
    application.state.database_settings = database_settings
    application.state.session_factory = None

    application.add_middleware(HTTPLoggingMiddleware)
    application.add_middleware(RequestIDMiddleware)

    application.include_router(api_router)

    return application


app = create_app()
