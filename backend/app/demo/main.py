import os
from secrets import compare_digest
from time import sleep
from typing import Annotated, Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Path,
    Response,
)
from pydantic import BaseModel, ConfigDict, Field

from app.demo.faults import (
    FaultController,
    FaultMode,
    FaultSnapshot,
)
from app.demo.metrics import DemoMetrics, MeasuredOrderRoute
from app.middleware.http_logging import HTTPLoggingMiddleware
from app.middleware.request_id import RequestIDMiddleware


class OrderResponse(BaseModel):
    order_id: int
    status: Literal["confirmed", "shipped"]
    total_paise: int
    currency: Literal["INR"] = "INR"


class FaultConfiguration(BaseModel):
    mode: FaultMode


class FaultResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instance_id: UUID
    generation: Annotated[int, Field(strict=True, ge=0)]


ORDERS = {
    1001: OrderResponse(
        order_id=1001,
        status="confirmed",
        total_paise=149900,
    ),
    1002: OrderResponse(
        order_id=1002,
        status="shipped",
        total_paise=249900,
    ),
}


def create_demo_app(
    *,
    fault_token: str | None = None,
) -> FastAPI:
    application = FastAPI(
        title="OpsPilot Demo API",
        description="Controlled operational workload for OpsPilotAI",
        version="0.1.0",
    )

    application.add_middleware(HTTPLoggingMiddleware)
    application.add_middleware(RequestIDMiddleware)

    faults = FaultController()

    application.state.demo_metrics = DemoMetrics()

    orders_router = APIRouter(
        route_class=MeasuredOrderRoute,
    )

    def require_fault_token(
        token: Annotated[
            str | None,
            Header(alias="X-Demo-Fault-Token"),
        ] = None,
    ) -> None:
        if not fault_token:
            raise HTTPException(
                status_code=404,
                detail="Not found",
            )

        if token is None or not compare_digest(
            token.encode(),
            fault_token.encode(),
        ):
            raise HTTPException(
                status_code=403,
                detail="Forbidden",
            )

    @application.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return application.state.demo_metrics.response()

    @application.get("/health")
    def health() -> dict[str, str]:
        return {
            "service": "demo-api",
            "status": "healthy",
        }

    @application.post(
        "/internal/faults",
        response_model=FaultConfiguration,
        include_in_schema=False,
        dependencies=[Depends(require_fault_token)],
    )
    def configure_faults(
        configuration: FaultConfiguration,
    ) -> FaultConfiguration:
        faults.set_mode(configuration.mode)

        return configuration

    @application.get(
        "/internal/faults/state",
        response_model=FaultSnapshot,
        include_in_schema=False,
        dependencies=[Depends(require_fault_token)],
    )
    def get_fault_state(
        response: Response,
    ) -> FaultSnapshot:
        response.headers["Cache-Control"] = "no-store"

        return faults.snapshot()

    @application.post(
        "/internal/faults/reset",
        response_model=FaultSnapshot,
        include_in_schema=False,
        dependencies=[Depends(require_fault_token)],
    )
    def reset_fault(
        request: FaultResetRequest,
    ) -> FaultSnapshot:
        snapshot = faults.reset_if_current(
            instance_id=request.instance_id,
            generation=request.generation,
        )

        if snapshot is None:
            raise HTTPException(
                status_code=409,
                detail="Fault state no longer matches",
            )

        return snapshot

    @orders_router.get(
        "/orders/{order_id}",
        response_model=OrderResponse,
    )
    def get_order(
        order_id: Annotated[int, Path(gt=0)],
    ) -> OrderResponse:
        order = ORDERS.get(order_id)

        if order is None:
            raise HTTPException(
                status_code=404,
                detail="Order not found",
            )

        mode = faults.next_mode()

        if mode == "error_rate":
            raise HTTPException(
                status_code=500,
                detail="Internal server error",
            )

        if mode == "high_latency":
            sleep(1.0)

        if mode == "dependency_failure":
            raise HTTPException(
                status_code=503,
                detail="Service temporarily unavailable",
            )

        return order

    application.include_router(orders_router)

    return application


app = create_demo_app(
    fault_token=os.getenv("OPSPILOT_DEMO_FAULT_TOKEN"),
)
