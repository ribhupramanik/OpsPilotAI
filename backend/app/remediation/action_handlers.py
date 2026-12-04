import sys
from datetime import datetime

import httpx

from app.agents.tools import (
    ALLOWED_UNAVAILABLE_REASONS,
    InvestigationTools,
)
from app.observability.metrics import (
    METRIC_QUERIES,
    MetricsCollector,
)


def _validate_target(
    target_service: str,
) -> None:
    if target_service != "demo-api":
        raise ValueError("Unsupported remediation target")


def _validate_evaluation_time(
    evaluation_time: datetime,
) -> None:
    if (
        evaluation_time.tzinfo is None
        or evaluation_time.utcoffset() is None
        or evaluation_time.timestamp() <= 0
    ):
        raise ValueError("Invalid diagnostic evaluation timestamp")


def check_service_health(
    *,
    demo_http: httpx.Client,
    target_service: str,
) -> dict:
    _validate_target(target_service)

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


def inspect_service_metrics(
    *,
    metrics_collector: MetricsCollector,
    target_service: str,
    evaluation_time: datetime,
) -> dict:
    _validate_target(target_service)
    _validate_evaluation_time(evaluation_time)

    timestamp = evaluation_time.timestamp()

    details = {
        "service_name": target_service,
        "evaluation_time": evaluation_time.isoformat(),
        "collection_status": "invalid",
    }

    result = {
        "action": "inspect_service_metrics",
        "status": "failed",
        "error_code": "invalid_metrics_snapshot",
        "details": details,
    }

    snapshot = metrics_collector.collect(
        evaluation_time=timestamp,
    )

    if snapshot.service_name != target_service or snapshot.evaluation_time != timestamp:
        return result

    measurements = {}
    unavailable = {}

    for field in METRIC_QUERIES:
        value = getattr(snapshot, field)

        if value is None:
            reason = snapshot.unavailable.get(
                field,
                "no_data",
            )

            if not isinstance(reason, str) or reason not in ALLOWED_UNAVAILABLE_REASONS:
                reason = "unknown"

            measurements[field] = None
            unavailable[field] = reason

            continue

        if (
            type(value) not in (int, float)
            or not 0 <= value <= sys.float_info.max
            or (field == "availability" and value not in (0.0, 1.0))
            or (field == "error_rate_percent" and value > 100)
        ):
            return result

        measurements[field] = value

    details.update(measurements)
    details["unavailable"] = unavailable

    if unavailable:
        details["collection_status"] = (
            "unavailable" if len(unavailable) == len(METRIC_QUERIES) else "partial"
        )

        result["error_code"] = "metrics_incomplete"

        return result

    details["collection_status"] = "available"
    result["status"] = "succeeded"
    result.pop("error_code")

    return result


def inspect_service_logs(
    *,
    investigation_tools: InvestigationTools,
    target_service: str,
    evaluation_time: datetime,
) -> dict:
    _validate_target(target_service)
    _validate_evaluation_time(evaluation_time)

    collected = investigation_tools.get_logs_at(
        target_service=target_service,
        evaluation_time=evaluation_time,
    )

    details = {
        "service_name": target_service,
        "evaluation_time": evaluation_time.isoformat(),
        "collection_status": collected.status,
        "observations": [observation.summary for observation in collected.observations],
        "limitations": list(collected.limitations),
    }

    result = {
        "action": "inspect_service_logs",
        "status": "failed",
        "details": details,
    }

    if collected.observations and collected.status in (
        "available",
        "partial",
        "possibly_truncated",
    ):
        result["status"] = "succeeded"

    elif collected.status == "query_failed":
        result["error_code"] = "logs_query_failed"

    else:
        result["error_code"] = "logs_unavailable"

    return result
