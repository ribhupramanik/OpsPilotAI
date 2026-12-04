import httpx
import pytest

from app.remediation.action_handlers import check_service_health

BASE_URL = "http://127.0.0.1:8002"


def test_check_service_health_returns_structured_result():
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            200,
            json={
                "service": "demo-api",
                "status": "healthy",
            },
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "succeeded",
        "details": {
            "service_name": "demo-api",
            "http_status": 200,
            "health_endpoint_ok": True,
        },
    }

    assert len(requests) == 1

    request = requests[0]

    assert request.method == "GET"
    assert str(request.url) == f"{BASE_URL}/health"
    assert request.content == b""

    assert "x-demo-fault-token" not in request.headers


@pytest.mark.parametrize(
    "status_code",
    [204, 302, 404, 500, 503],
)
def test_check_service_health_handles_unexpected_http_status(
    status_code,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(
            status_code,
            headers={
                "Location": "https://example.com/redirect",
            },
            text="Sensitive internal service information",
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "failed",
        "error_code": "health_http_error",
        "details": {
            "service_name": "demo-api",
            "http_status": status_code,
            "health_endpoint_ok": False,
        },
    }

    assert len(requests) == 1

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "response_body",
    [
        b'{"service":"another-api","status":"healthy"}',
        b'{"service":"demo-api","status":"unhealthy"}',
        b'["demo-api","healthy"]',
        b"invalid-json",
        (
            b'{"service":"demo-api","status":"healthy",'
            b'"secret":"Sensitive internal information"}'
        ),
    ],
)
def test_check_service_health_rejects_invalid_response(
    response_body,
):
    def handler(request):
        return httpx.Response(
            200,
            content=response_body,
            headers={
                "Content-Type": "application/json",
            },
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "failed",
        "error_code": "invalid_health_response",
        "details": {
            "service_name": "demo-api",
            "http_status": 200,
            "health_endpoint_ok": False,
        },
    }

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "error_type",
    [
        httpx.ConnectError,
        httpx.ReadTimeout,
        httpx.RemoteProtocolError,
    ],
)
def test_check_service_health_handles_transport_errors(
    error_type,
):
    requests = []

    def handler(request):
        requests.append(request)

        raise error_type(
            "Sensitive internal connection information",
            request=request,
        )

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        result = check_service_health(
            demo_http=client,
            target_service="demo-api",
        )

    assert result == {
        "action": "check_service_health",
        "status": "failed",
        "error_code": "health_request_failed",
        "details": {
            "service_name": "demo-api",
            "health_endpoint_ok": False,
        },
    }

    assert len(requests) == 1

    assert "Sensitive" not in str(result)


@pytest.mark.parametrize(
    "target_service",
    [
        "production-api",
        "unknown-service",
        "http://example.com",
        "../internal/faults",
    ],
)
def test_check_service_health_rejects_unsupported_target(
    target_service,
):
    requests = []

    def handler(request):
        requests.append(request)

        return httpx.Response(200)

    with httpx.Client(
        base_url=BASE_URL,
        transport=httpx.MockTransport(handler),
        trust_env=False,
    ) as client:
        with pytest.raises(
            ValueError,
            match="Unsupported remediation target",
        ):
            check_service_health(
                demo_http=client,
                target_service=target_service,
            )

    assert requests == []
