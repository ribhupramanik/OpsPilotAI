from collections.abc import Awaitable, Callable
from time import perf_counter

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from starlette.exceptions import HTTPException


class DemoMetrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()

        self.requests = Counter(
            "opspilot_demo_http_requests_total",
            "Total HTTP order requests",
            ("method", "route", "status"),
            registry=self.registry,
        )

        self.duration = Histogram(
            "opspilot_demo_http_request_duration_seconds",
            "HTTP order request duration in seconds",
            ("method", "route"),
            buckets=(
                0.005,
                0.01,
                0.025,
                0.05,
                0.1,
                0.25,
                0.5,
                1.0,
                1.5,
                2.0,
                5.0,
            ),
            registry=self.registry,
        )

    def record(
        self,
        method: str,
        route: str,
        status: int,
        duration: float,
    ) -> None:
        self.requests.labels(
            method=method,
            route=route,
            status=str(status),
        ).inc()

        self.duration.labels(
            method=method,
            route=route,
        ).observe(duration)

    def response(self) -> Response:
        return Response(
            content=generate_latest(self.registry),
            headers={
                "Content-Type": CONTENT_TYPE_LATEST,
            },
        )


class MeasuredOrderRoute(APIRoute):
    def get_route_handler(
        self,
    ) -> Callable[[Request], Awaitable[Response]]:
        original_handler = super().get_route_handler()

        async def measured_handler(
            request: Request,
        ) -> Response:
            metrics: DemoMetrics = request.app.state.demo_metrics

            started = perf_counter()
            status = 500

            try:
                response = await original_handler(request)
                status = response.status_code

                return response

            except HTTPException as error:
                status = error.status_code
                raise

            except RequestValidationError:
                status = 422
                raise

            finally:
                metrics.record(
                    method=request.method,
                    route=self.path,
                    status=status,
                    duration=perf_counter() - started,
                )

        return measured_handler
