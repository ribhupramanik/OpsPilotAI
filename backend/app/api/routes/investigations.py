from collections.abc import Iterator
from contextlib import ExitStack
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
from sqlalchemy.orm import Session

from app.agents.config import LLMSettings
from app.agents.graph import InvestigationAgent
from app.agents.llm import create_llm
from app.agents.service import InvestigationService
from app.agents.tools import InvestigationTools
from app.api.dependencies import get_database_session
from app.api.operator_auth import require_operator
from app.core.service_endpoints import ServiceEndpoints
from app.models.investigation import Investigation
from app.monitoring.runtime import MonitoringSettings
from app.observability.loki import LokiClient
from app.observability.metrics import MetricsCollector
from app.observability.prometheus import PrometheusClient
from app.remediation.fault_client import FaultControlClient
from app.remediation.fault_config import FaultCaptureSettings
from app.schemas.investigation import (
    InvestigationCreatedResponse,
    InvestigationResponse,
)

router = APIRouter(
    tags=["Investigations"],
    dependencies=[Depends(require_operator)],
)


def get_investigation_session(
    request: Request,
) -> Iterator[Session]:
    if (
        getattr(
            request.app.state,
            "session_factory",
            None,
        )
        is None
    ):
        raise HTTPException(
            status_code=503,
            detail="Investigation data unavailable",
        )

    yield from get_database_session(request)


def get_investigation_service(
    request: Request,
    incident_id: UUID,
) -> Iterator[InvestigationService]:
    factory = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    if factory is None:
        raise HTTPException(
            status_code=503,
            detail="Investigation data unavailable",
        )

    try:
        llm_settings = LLMSettings()
        monitoring_settings = MonitoringSettings()
        fault_settings = FaultCaptureSettings()
        endpoints = ServiceEndpoints()

    except ValidationError:
        raise HTTPException(
            status_code=503,
            detail="Investigation service unavailable",
        ) from None

    with (
        HTTPClient(
            base_url=endpoints.prometheus_url,
            timeout=monitoring_settings.http_timeout_seconds,
            trust_env=False,
        ) as prometheus_http,
        HTTPClient(
            base_url=endpoints.loki_url,
            timeout=monitoring_settings.http_timeout_seconds,
            trust_env=False,
        ) as loki_http,
        ExitStack() as stack,
    ):
        fault_client = None

        if fault_settings.fault_token is not None:
            demo_http = stack.enter_context(
                HTTPClient(
                    base_url=endpoints.demo_url,
                    timeout=monitoring_settings.http_timeout_seconds,
                    trust_env=False,
                    follow_redirects=False,
                )
            )

            fault_client = FaultControlClient(
                demo_http=demo_http,
                fault_token=(fault_settings.fault_token.get_secret_value()),
            )

        model = create_llm(llm_settings)

        tools = InvestigationTools(
            metrics_collector=MetricsCollector(PrometheusClient(prometheus_http)),
            loki_client=LokiClient(loki_http),
        )

        agent = InvestigationAgent(
            model=model,
            tools=tools,
        )

        yield InvestigationService(
            agent=agent,
            session_factory=factory,
            model_name=llm_settings.model,
            fault_client=fault_client,
        )


@router.post(
    "/incidents/{incident_id}/investigations",
    response_model=InvestigationCreatedResponse,
    status_code=201,
)
def create_investigation(
    incident_id: UUID,
    response: Response,
    service: Annotated[
        InvestigationService,
        Depends(get_investigation_service),
    ],
) -> InvestigationCreatedResponse:
    try:
        investigation_id = service.run(incident_id)

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Incident not found",
        ) from None

    except ValueError:
        raise HTTPException(
            status_code=409,
            detail="Incident is not eligible for investigation",
        ) from None

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Investigation data unavailable",
        ) from None

    response.headers["Location"] = f"/investigations/{investigation_id}"

    return InvestigationCreatedResponse(
        investigation_id=investigation_id,
    )


@router.get(
    "/investigations/{investigation_id}",
    response_model=InvestigationResponse,
)
def retrieve_investigation(
    investigation_id: UUID,
    session: Annotated[
        Session,
        Depends(get_investigation_session),
    ],
) -> InvestigationResponse:
    try:
        investigation = session.get(
            Investigation,
            investigation_id,
        )

    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Investigation data unavailable",
        ) from None

    if investigation is None:
        raise HTTPException(
            status_code=404,
            detail="Investigation not found",
        )

    return InvestigationResponse.model_validate(investigation)
