from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
)
from httpx import Client as HTTPClient
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.agents.tools import InvestigationTools
from app.api.operator_auth import require_operator
from app.monitoring.runtime import MonitoringSettings
from app.observability.loki import LokiClient
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient
from app.remediation.action_dispatcher import ActionDispatcher
from app.remediation.execution_repository import ExecutionConflictError
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.execution_schemas import ExecutionRequest
from app.remediation.execution_service import ExecutionService
from app.remediation.fault_client import FaultControlClient
from app.remediation.fault_config import FaultCaptureSettings
from app.schemas.execution import ExecutionCreatedResponse

router = APIRouter(
    tags=["Execution"],
    dependencies=[Depends(require_operator)],
)


def get_execution_service(
    request: Request,
) -> Iterator[ExecutionService]:
    factory = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    if factory is None:
        raise HTTPException(
            status_code=503,
            detail="Execution data unavailable",
        )

    try:
        monitoring_settings = MonitoringSettings()
        fault_settings = FaultCaptureSettings()

    except ValidationError:
        raise HTTPException(
            status_code=503,
            detail="Execution service unavailable",
        ) from None

    if fault_settings.fault_token is None:
        raise HTTPException(
            status_code=503,
            detail="Execution service unavailable",
        )

    with (
        HTTPClient(
            base_url="http://127.0.0.1:8002",
            timeout=monitoring_settings.http_timeout_seconds,
            trust_env=False,
            follow_redirects=False,
        ) as demo_http,
        HTTPClient(
            base_url="http://127.0.0.1:9090",
            timeout=monitoring_settings.http_timeout_seconds,
            trust_env=False,
            follow_redirects=False,
        ) as prometheus_http,
        HTTPClient(
            base_url="http://127.0.0.1:3100",
            timeout=monitoring_settings.http_timeout_seconds,
            trust_env=False,
            follow_redirects=False,
        ) as loki_http,
    ):
        prometheus_client = PrometheusClient(
            prometheus_http,
        )

        metrics_collector = MetricsCollector(
            prometheus_client,
        )

        investigation_tools = InvestigationTools(
            metrics_collector=metrics_collector,
            loki_client=LokiClient(loki_http),
        )

        fault_client = FaultControlClient(
            demo_http=demo_http,
            fault_token=(fault_settings.fault_token.get_secret_value()),
        )

        dispatcher = ActionDispatcher(
            demo_http=demo_http,
            metrics_collector=metrics_collector,
            investigation_tools=investigation_tools,
            fault_client=fault_client,
            prometheus_client=prometheus_client,
        )

        yield ExecutionService(
            session_factory=factory,
            dispatcher=dispatcher,
            clock=lambda: datetime.now(UTC),
        )


@router.post(
    "/remediation-attempts/{attempt_id}/executions",
    response_model=ExecutionCreatedResponse,
    status_code=201,
)
def create_execution(
    attempt_id: UUID,
    request: ExecutionRequest,
    response: Response,
    operator_id: Annotated[
        str,
        Depends(require_operator),
    ],
    service: Annotated[
        ExecutionService,
        Depends(get_execution_service),
    ],
) -> ExecutionCreatedResponse:
    try:
        execution_id = service.run(
            attempt_id=attempt_id,
            request=request,
            operator_id=operator_id,
        )

    except ExecutionConflictError:
        raise HTTPException(
            status_code=409,
            detail="Remediation execution conflict",
        ) from None

    except ExecutionSafetyError:
        raise HTTPException(
            status_code=409,
            detail="Remediation execution rejected",
        ) from None

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Execution authorization records not found",
        ) from None

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Execution data unavailable",
        ) from None

    except ValueError:
        raise HTTPException(
            status_code=500,
            detail="Execution processing failed",
        ) from None

    response.headers["Location"] = f"/executions/{execution_id}"

    response.headers["Cache-Control"] = "no-store"

    return ExecutionCreatedResponse(
        execution_id=execution_id,
    )
