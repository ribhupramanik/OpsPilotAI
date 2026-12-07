from fastapi import APIRouter

from app.api.routes import (
    approvals,
    dashboard,
    execution,
    health,
    incidents,
    investigations,
    readiness,
    remediation,
)

api_router = APIRouter()

api_router.include_router(health.router)
api_router.include_router(readiness.router)
api_router.include_router(incidents.router)
api_router.include_router(investigations.router)
api_router.include_router(remediation.router)
api_router.include_router(approvals.router)
api_router.include_router(execution.router)
api_router.include_router(dashboard.router)
