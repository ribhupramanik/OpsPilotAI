import os
from secrets import compare_digest
from time import sleep
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Path
from pydantic import BaseModel

from app.demo.faults import FaultController, FaultMode


class OrderResponse(BaseModel):
    order_id: int
    status: Literal["confirmed", "shipped"]
    total_paise: int
    currency: Literal["INR"] = "INR"


class FaultConfiguration(BaseModel):
    mode: FaultMode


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

    faults = FaultController()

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
    )
    def configure_faults(
        configuration: FaultConfiguration,
        token: Annotated[
            str | None,
            Header(alias="X-Demo-Fault-Token"),
        ] = None,
    ) -> FaultConfiguration:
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

        faults.set_mode(configuration.mode)

        return configuration

    @application.get(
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

    return application


app = create_demo_app(
    fault_token=os.getenv("OPSPILOT_DEMO_FAULT_TOKEN"),
)
