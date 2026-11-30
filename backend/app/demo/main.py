from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path
from pydantic import BaseModel


class OrderResponse(BaseModel):
    order_id: int
    status: Literal["confirmed", "shipped"]
    total_paise: int
    currency: Literal["INR"] = "INR"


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


def create_demo_app() -> FastAPI:
    application = FastAPI(
        title="OpsPilot Demo API",
        description="Controlled operational workload for OpsPilotAI",
        version="0.1.0",
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {
            "service": "demo-api",
            "status": "healthy",
        }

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

        return order

    return application


app = create_demo_app()
