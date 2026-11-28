import logging
from time import perf_counter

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

        await self.app(scope, receive, send_with_logging)

        if status_code is not None:
            duration_ms = round(
                (perf_counter() - started_at) * 1000,
                2,
            )

            route = scope.get("route")
            path = getattr(route, "path", "unmatched")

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
                    "event": "http_request_completed",
                    "method": scope["method"],
                    "path": path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
