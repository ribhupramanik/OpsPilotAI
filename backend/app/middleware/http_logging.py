import logging
from time import perf_counter

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("opspilot.http")


class HTTPLoggingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started_at = perf_counter()
        status_code: int | None = None

        async def send_with_logging(message: Message) -> None:
            nonlocal status_code

            if message["type"] == "http.response.start":
                status_code = message["status"]

            await send(message)

        def build_log_context(response_status: int) -> dict:
            duration_ms = round(
                (perf_counter() - started_at) * 1000,
                2,
            )

            route = scope.get("route")
            path = getattr(route, "path", "unmatched")

            return {
                "method": scope["method"],
                "path": path,
                "status_code": response_status,
                "duration_ms": duration_ms,
            }

        try:
            await self.app(scope, receive, send_with_logging)
        except Exception as exc:
            failure_status = status_code if status_code is not None else 500

            logger.error(
                "HTTP request failed",
                extra={
                    **build_log_context(failure_status),
                    "event": "http_request_failed",
                    "error_type": type(exc).__name__,
                },
            )

            if status_code is not None:
                raise

            response = JSONResponse(
                status_code=500,
                content={"detail": "Internal server error"},
            )

            await response(scope, receive, send_with_logging)
            return

        if status_code is not None:
            if status_code >= 500:
                level = logging.ERROR
            elif status_code >= 400:
                level = logging.WARNING
            else:
                level = logging.INFO

            logger.log(
                level,
                "HTTP request completed",
                extra={
                    **build_log_context(status_code),
                    "event": "http_request_completed",
                },
            )
