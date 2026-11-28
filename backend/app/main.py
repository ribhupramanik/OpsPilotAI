from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        description="Agentic incident investigation and remediation system",
        version=settings.app_version,
        debug=settings.debug,
    )

    application.state.settings = settings
    application.include_router(api_router)

    return application


app = create_app()
