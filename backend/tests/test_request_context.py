import asyncio
import json
import logging
from unittest.mock import AsyncMock

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.main import create_app
from app.middleware.request_id import RequestIDMiddleware


def create_formatted_log():
    record = logging.LogRecord(
        name="opspilot.test",
        level=logging.INFO,
        pathname="test_request_context.py",
        lineno=1,
        msg="Processing request",
        args=(),
        exc_info=None,
    )

    return json.loads(JsonFormatter().format(record))


@pytest.fixture
def application():
    settings = Settings(
        environment="testing",
        debug=False,
        _env_file=None,
    )

    return create_app(settings)


def test_request_context_is_empty_outside_request():
    from app.core.request_context import get_request_id

    assert get_request_id() is None
    assert "request_id" not in create_formatted_log()


@pytest.mark.parametrize("path", ["/async-context", "/sync-context"])
def test_formatter_automatically_includes_request_id(application, path):
    @application.get("/async-context")
    async def async_context(request: Request):
        return {
            "state_id": request.state.request_id,
            "log": create_formatted_log(),
        }

    @application.get("/sync-context")
    def sync_context(request: Request):
        return {
            "state_id": request.state.request_id,
            "log": create_formatted_log(),
        }

    client = TestClient(application)
    response = client.get(path)

    assert response.status_code == 200

    result = response.json()
    request_id = response.headers["X-Request-ID"]

    assert result["state_id"] == request_id
    assert result["log"]["request_id"] == request_id


@pytest.mark.parametrize("raise_error", [False, True])
def test_request_context_is_reset_after_request(raise_error):
    from app.core.request_context import get_request_id

    async def downstream(scope, receive, send):
        assert get_request_id() == scope["state"]["request_id"]

        if raise_error:
            raise RuntimeError("Simulated request failure")

    async def run_test():
        middleware = RequestIDMiddleware(downstream)
        scope = {"type": "http", "state": {}}

        assert get_request_id() is None

        if raise_error:
            with pytest.raises(RuntimeError, match="Simulated request failure"):
                await middleware(scope, AsyncMock(), AsyncMock())
        else:
            await middleware(scope, AsyncMock(), AsyncMock())

        assert get_request_id() is None

    asyncio.run(run_test())


def test_concurrent_requests_have_isolated_contexts():
    from app.core.request_context import get_request_id

    async def run_test():
        ready = asyncio.Event()
        started = 0
        observed_ids = []

        async def downstream(scope, receive, send):
            nonlocal started

            initial_id = get_request_id()

            assert initial_id is not None
            assert initial_id == scope["state"]["request_id"]

            started += 1

            if started == 2:
                ready.set()

            await asyncio.wait_for(ready.wait(), timeout=2)

            assert get_request_id() == initial_id
            assert create_formatted_log()["request_id"] == initial_id

            observed_ids.append(initial_id)

        middleware = RequestIDMiddleware(downstream)

        await asyncio.gather(
            middleware(
                {"type": "http", "state": {}},
                AsyncMock(),
                AsyncMock(),
            ),
            middleware(
                {"type": "http", "state": {}},
                AsyncMock(),
                AsyncMock(),
            ),
        )

        assert len(observed_ids) == 2
        assert len(set(observed_ids)) == 2
        assert get_request_id() is None

    asyncio.run(run_test())
