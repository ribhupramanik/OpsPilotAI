import logging
import re
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.agents.graph import (
    InvestigationAgent,
    InvestigationExecutionError,
)
from app.agents.repository import InvestigationRepository
from app.core.database import session_scope
from app.remediation.fault_binding import (
    capture_fault_state,
    select_stable_fault,
)
from app.remediation.fault_client import FaultControlClient

logger = logging.getLogger("opspilot.investigation")


class InvestigationService:
    def __init__(
        self,
        *,
        agent: InvestigationAgent,
        session_factory: sessionmaker[Session],
        model_name: str,
        fault_client: FaultControlClient | None = None,
    ) -> None:
        self._agent = agent
        self._session_factory = session_factory
        self._model_name = model_name
        self._fault_client = fault_client

    def run(
        self,
        incident_id: UUID,
    ) -> UUID:
        with session_scope(self._session_factory) as session:
            repository = InvestigationRepository(session)

            context = repository.load_context(incident_id)

        fault_client = (
            self._fault_client if context.service_name == "demo-api" else None
        )

        before = capture_fault_state(
            fault_client=fault_client,
        )

        try:
            state = self._agent.investigate(context)

        except InvestigationExecutionError as error:
            with session_scope(self._session_factory) as session:
                repository = InvestigationRepository(session)

                investigation_id = repository.save_failure(
                    context=context,
                    error=error,
                    model_name=self._model_name,
                )

                session.commit()

            detail = error.detail or ""

            if detail != "provider_error" and not re.fullmatch(
                r"http_[1-5][0-9]{2}",
                detail,
            ):
                detail = "unavailable"

            logger.warning(
                "Investigation failed: "
                "investigation_id=%s incident_id=%s "
                "model=%s error_code=%s stage=%s detail=%s",
                investigation_id,
                incident_id,
                self._model_name,
                error.code,
                error.stage,
                detail,
                extra={
                    "event": "investigation_failed",
                },
            )

        else:
            after = capture_fault_state(
                fault_client=fault_client,
            )

            stable_fault = select_stable_fault(
                context=context,
                before=before,
                after=after,
            )

            if stable_fault is not None and state["status"] == "completed":
                if state["incident_context"] != context:
                    raise ValueError("Invalid investigation result")

                context = context.model_copy(
                    update={
                        "fault_state": stable_fault,
                    },
                )

                state = {
                    **state,
                    "incident_context": context,
                }

            with session_scope(self._session_factory) as session:
                repository = InvestigationRepository(session)

                investigation_id = repository.save_result(
                    context=context,
                    state=state,
                    model_name=self._model_name,
                )

                session.commit()

        return investigation_id
