from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    RemediationExecution,
    RemediationRecoveryAttempt,
)
from app.remediation.execution_read_repository import (
    ExecutionReadRepository,
)


@pytest.fixture
def session():
    return Mock(spec=Session)


@pytest.fixture
def repository(session):
    return ExecutionReadRepository(session)


@pytest.fixture
def execution():
    return RemediationExecution(
        id=uuid4(),
        remediation_attempt_id=uuid4(),
        status="pending_recovery",
    )


def assert_read_only(session):
    session.add.assert_not_called()
    session.delete.assert_not_called()
    session.flush.assert_not_called()
    session.commit.assert_not_called()
    session.rollback.assert_not_called()
    session.close.assert_not_called()
    session.execute.assert_not_called()


def test_get_execution_returns_persisted_record(
    repository,
    session,
    execution,
):
    session.get.return_value = execution

    result = repository.get_execution(
        execution.id,
    )

    assert result is execution

    session.get.assert_called_once_with(
        RemediationExecution,
        execution.id,
    )

    assert_read_only(session)


def test_get_execution_returns_none_when_missing(
    repository,
    session,
):
    execution_id = uuid4()

    session.get.return_value = None

    result = repository.get_execution(
        execution_id,
    )

    assert result is None

    session.get.assert_called_once_with(
        RemediationExecution,
        execution_id,
    )

    assert_read_only(session)


def test_get_execution_propagates_database_failure(
    repository,
    session,
):
    error = SQLAlchemyError(
        "Synthetic execution retrieval failure",
    )

    session.get.side_effect = error

    with pytest.raises(SQLAlchemyError) as captured:
        repository.get_execution(
            uuid4(),
        )

    assert captured.value is error

    assert_read_only(session)


def test_get_execution_for_attempt_returns_record(
    repository,
    session,
    execution,
):
    session.scalar.return_value = execution

    result = repository.get_execution_for_attempt(
        execution.remediation_attempt_id,
    )

    assert result is execution

    session.scalar.assert_called_once()

    statement = session.scalar.call_args.args[0]

    expected = select(RemediationExecution).where(
        RemediationExecution.remediation_attempt_id == execution.remediation_attempt_id,
    )

    assert statement.compare(expected)

    session.get.assert_not_called()

    assert_read_only(session)


def test_get_execution_for_attempt_returns_none_when_missing(
    repository,
    session,
):
    attempt_id = uuid4()

    session.scalar.return_value = None

    result = repository.get_execution_for_attempt(
        attempt_id,
    )

    assert result is None

    session.scalar.assert_called_once()

    statement = session.scalar.call_args.args[0]

    expected = select(RemediationExecution).where(
        RemediationExecution.remediation_attempt_id == attempt_id,
    )

    assert statement.compare(expected)

    assert_read_only(session)


def test_get_execution_for_attempt_propagates_database_failure(
    repository,
    session,
):
    error = SQLAlchemyError(
        "Synthetic attempt execution retrieval failure",
    )

    session.scalar.side_effect = error

    with pytest.raises(SQLAlchemyError) as captured:
        repository.get_execution_for_attempt(
            uuid4(),
        )

    assert captured.value is error

    assert_read_only(session)


def test_list_recovery_attempts_returns_ordered_history(
    repository,
    session,
    execution,
):
    first = RemediationRecoveryAttempt(
        execution_id=execution.id,
        attempt_number=1,
        claim_token=uuid4(),
        status="retry",
    )

    second = RemediationRecoveryAttempt(
        execution_id=execution.id,
        attempt_number=2,
        claim_token=uuid4(),
        status="succeeded",
    )

    session.get.return_value = execution

    session.scalars.return_value.all.return_value = [
        first,
        second,
    ]

    result = repository.list_recovery_attempts(
        execution.id,
    )

    assert result == [
        first,
        second,
    ]

    session.get.assert_called_once_with(
        RemediationExecution,
        execution.id,
    )

    session.scalars.assert_called_once()

    statement = session.scalars.call_args.args[0]

    expected = (
        select(RemediationRecoveryAttempt)
        .where(
            RemediationRecoveryAttempt.execution_id == execution.id,
        )
        .order_by(
            RemediationRecoveryAttempt.attempt_number,
        )
    )

    assert statement.compare(expected)

    session.scalars.return_value.all.assert_called_once_with()

    assert_read_only(session)


def test_list_recovery_attempts_returns_empty_history(
    repository,
    session,
    execution,
):
    session.get.return_value = execution

    session.scalars.return_value.all.return_value = []

    result = repository.list_recovery_attempts(
        execution.id,
    )

    assert result == []

    session.scalars.assert_called_once()

    assert_read_only(session)


def test_list_recovery_attempts_rejects_missing_execution(
    repository,
    session,
):
    execution_id = uuid4()

    session.get.return_value = None

    with pytest.raises(
        LookupError,
        match="Execution not found",
    ):
        repository.list_recovery_attempts(
            execution_id,
        )

    session.get.assert_called_once_with(
        RemediationExecution,
        execution_id,
    )

    session.scalars.assert_not_called()

    assert_read_only(session)


def test_list_recovery_attempts_propagates_execution_lookup_failure(
    repository,
    session,
):
    error = SQLAlchemyError(
        "Synthetic parent execution lookup failure",
    )

    session.get.side_effect = error

    with pytest.raises(SQLAlchemyError) as captured:
        repository.list_recovery_attempts(
            uuid4(),
        )

    assert captured.value is error

    session.scalars.assert_not_called()

    assert_read_only(session)


def test_list_recovery_attempts_propagates_history_query_failure(
    repository,
    session,
    execution,
):
    session.get.return_value = execution

    error = SQLAlchemyError(
        "Synthetic recovery history retrieval failure",
    )

    session.scalars.side_effect = error

    with pytest.raises(SQLAlchemyError) as captured:
        repository.list_recovery_attempts(
            execution.id,
        )

    assert captured.value is error

    assert_read_only(session)


def test_list_recovery_attempts_propagates_result_loading_failure(
    repository,
    session,
    execution,
):
    session.get.return_value = execution

    error = SQLAlchemyError(
        "Synthetic recovery history loading failure",
    )

    session.scalars.return_value.all.side_effect = error

    with pytest.raises(SQLAlchemyError) as captured:
        repository.list_recovery_attempts(
            execution.id,
        )

    assert captured.value is error

    assert_read_only(session)
