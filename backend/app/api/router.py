from fastapi import APIRouter

from app.api.routes import (
    health,
    incidents,
    investigations,
    readiness,
)

api_router = APIRouter()

api_router.include_router(health.router)
api_router.include_router(readiness.router)
api_router.include_router(incidents.router)
api_router.include_router(investigations.router)
