from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.agents.graph import (
    InvestigationAgent,
    InvestigationExecutionError,
)
from app.agents.repository import InvestigationRepository
from app.core.database import session_scope


class InvestigationService:
    def __init__(
        self,
        *,
        agent: InvestigationAgent,
        session_factory: sessionmaker[Session],
        model_name: str,
    ) -> None:
        self._agent = agent
        self._session_factory = session_factory
        self._model_name = model_name

    def run(
        self,
        incident_id: UUID,
    ) -> UUID:
        with session_scope(self._session_factory) as session:
            repository = InvestigationRepository(session)

            context = repository.load_context(incident_id)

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

        else:
            with session_scope(self._session_factory) as session:
                repository = InvestigationRepository(session)

                investigation_id = repository.save_result(
                    context=context,
                    state=state,
                    model_name=self._model_name,
                )

                session.commit()

        return investigation_id
