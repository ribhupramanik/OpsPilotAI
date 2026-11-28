import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.middleware.http_logging import HTTPLoggingMiddleware
from app.middleware.request_id import RequestIDMiddleware


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = application.state.settings

    configure_logging(settings.log_level)

    logger = logging.getLogger("opspilot.application")

    logger.info(
        "Application started",
        extra={"event": "application_started"},
    )

    try:
        yield
    finally:
        logger.info(
            "Application stopped",
            extra={"event": "application_stopped"},
        )

        parent_logger = logging.getLogger("opspilot")

        for handler in parent_logger.handlers[:]:
            parent_logger.removeHandler(handler)
            handler.close()


def create_app(settings: Settings | None = None) -> FastAPI:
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

    application.add_middleware(HTTPLoggingMiddleware)
    application.add_middleware(RequestIDMiddleware)

    application.include_router(api_router)

    return application


app = create_app()
