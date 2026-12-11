import logging
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from app.agents.graph import InvestigationExecutionError
from app.agents.service import InvestigationService


@pytest.mark.parametrize(
    "code, stage, detail, expected_detail",
    [
        ("provider_error", "finalize", "http_400", "http_400"),
        ("provider_error", "reason", "http_429", "http_429"),
        ("provider_error", "finalize", "provider_error", "provider_error"),
        ("invalid_report", "finalize", None, "unavailable"),
        ("deadline_exceeded", "execute_tools", None, "unavailable"),
        (
            "provider_error",
            "finalize",
            "sensitive-provider-response",
            "unavailable",
        ),
    ],
)
def test_investigation_logs_sanitized_committed_failure(
    caplog,
    code,
    stage,
    detail,
    expected_detail,
):
    incident_id = uuid4()
    investigation_id = uuid4()

    context = Mock(
        incident_id=incident_id,
        service_name="demo-api",
    )

    error = InvestigationExecutionError(
        code=code,
        stage=stage,
        detail=detail,
    )

    agent = Mock()
    agent.investigate.side_effect = error

    session = Mock()
    factory = Mock(return_value=session)

    repository = Mock()
    repository.load_context.return_value = context
    repository.save_failure.return_value = investigation_id

    service = InvestigationService(
        agent=agent,
        session_factory=factory,
        model_name="openai/gpt-oss-20b",
    )

    with (
        patch(
            "app.agents.service.InvestigationRepository",
            return_value=repository,
        ),
        caplog.at_level(
            logging.WARNING,
            logger="opspilot.investigation",
        ),
    ):
        result = service.run(incident_id)

    assert result == investigation_id

    repository.save_failure.assert_called_once_with(
        context=context,
        error=error,
        model_name="openai/gpt-oss-20b",
    )

    session.commit.assert_called_once_with()

    records = [
        record for record in caplog.records if record.name == "opspilot.investigation"
    ]

    assert len(records) == 1

    record = records[0]

    assert record.levelno == logging.WARNING
    assert record.event == "investigation_failed"

    message = record.getMessage()

    assert str(incident_id) in message
    assert str(investigation_id) in message
    assert f"error_code={code}" in message
    assert f"stage={stage}" in message
    assert f"detail={expected_detail}" in message
    assert "openai/gpt-oss-20b" in message
    assert "sensitive-provider-response" not in message


def test_investigation_does_not_log_committed_failure_on_rollback(
    caplog,
):
    incident_id = uuid4()

    context = Mock(
        incident_id=incident_id,
        service_name="demo-api",
    )

    agent = Mock()

    agent.investigate.side_effect = InvestigationExecutionError(
        code="provider_error",
        stage="finalize",
        detail="http_400",
    )

    session = Mock()

    session.commit.side_effect = RuntimeError("Database commit failed")

    factory = Mock(return_value=session)

    repository = Mock()
    repository.load_context.return_value = context
    repository.save_failure.return_value = uuid4()

    service = InvestigationService(
        agent=agent,
        session_factory=factory,
        model_name="openai/gpt-oss-20b",
    )

    with (
        patch(
            "app.agents.service.InvestigationRepository",
            return_value=repository,
        ),
        caplog.at_level(
            logging.WARNING,
            logger="opspilot.investigation",
        ),
        pytest.raises(
            RuntimeError,
            match="Database commit failed",
        ),
    ):
        service.run(incident_id)

    session.rollback.assert_called_once_with()

    assert not any(
        getattr(record, "event", None) == "investigation_failed"
        for record in caplog.records
    )
