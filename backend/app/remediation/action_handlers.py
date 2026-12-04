import httpx


def check_service_health(
    *,
    demo_http: httpx.Client,
    target_service: str,
) -> dict:
    if target_service != "demo-api":
        raise ValueError("Unsupported remediation target")

    details = {
        "service_name": target_service,
        "health_endpoint_ok": False,
    }

    result = {
        "action": "check_service_health",
        "status": "failed",
        "details": details,
    }

    try:
        response = demo_http.get(
            "/health",
            follow_redirects=False,
        )

    except httpx.RequestError:
        result["error_code"] = "health_request_failed"

        return result

    details["http_status"] = response.status_code

    if response.status_code != 200:
        result["error_code"] = "health_http_error"

        return result

    try:
        payload = response.json()

    except (ValueError, RecursionError):
        result["error_code"] = "invalid_health_response"

        return result

    if payload != {
        "service": "demo-api",
        "status": "healthy",
    }:
        result["error_code"] = "invalid_health_response"

        return result

    details["health_endpoint_ok"] = True
    result["status"] = "succeeded"

    return result
