from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.core.database import session_scope
from app.remediation.planner import (
    RemediationPlanner,
    RemediationPlanningError,
)
from app.remediation.repository import RemediationRepository


class RemediationService:
    def __init__(
        self,
        *,
        planner: RemediationPlanner,
        session_factory: sessionmaker[Session],
        model_name: str,
    ) -> None:
        self._planner = planner
        self._session_factory = session_factory
        self._model_name = model_name

    def run(self, investigation_id: UUID) -> UUID:
        with session_scope(self._session_factory) as session:
            repository = RemediationRepository(session)

            inputs = repository.load_inputs(investigation_id)

        try:
            result = self._planner.propose(
                context=inputs.context,
                report=inputs.report,
                evidence=inputs.evidence,
            )

        except RemediationPlanningError as error:
            with session_scope(self._session_factory) as session:
                repository = RemediationRepository(session)

                attempt_id = repository.save_failure(
                    investigation_id=investigation_id,
                    model_name=self._model_name,
                    error=error,
                )

                session.commit()

            return attempt_id

        with session_scope(self._session_factory) as session:
            repository = RemediationRepository(session)

            attempt_id = repository.save_result(
                investigation_id=investigation_id,
                model_name=self._model_name,
                result=result,
            )

            session.commit()

        return attempt_id
