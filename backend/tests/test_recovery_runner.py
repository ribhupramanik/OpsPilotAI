from threading import Event
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.remediation import recovery_runner
from app.remediation.execution_safety import ExecutionSafetyError
from app.remediation.reconciliation_service import (
    RecoveryReconciliationService,
)
from app.remediation.recovery_runner import RecoveryRunner


@pytest.fixture
def session():
    return Mock(spec=Session)


@pytest.fixture
def session_factory(session):
    return Mock(return_value=session)


@pytest.fixture
def reconciliation_service():
    service = Mock(spec=RecoveryReconciliationService)
    service.reconcile.return_value = "succeeded"
    return service


@pytest.fixture
def repository(monkeypatch):
    repository = Mock()

    repository.list_pending_recovery_ids.return_value = []

    constructor = Mock(return_value=repository)

    monkeypatch.setattr(
        recovery_runner,
        "ExecutionReadRepository",
        constructor,
        raising=False,
    )

    return repository


@pytest.fixture
def runner(
    session_factory,
    reconciliation_service,
):
    return RecoveryRunner(
        session_factory=session_factory,
        reconciliation_service=reconciliation_service,
        batch_size=2,
        interval_seconds=5,
    )


@pytest.mark.parametrize(
    "interval",
    [
        -1,
        0,
        0.5,
        301,
        True,
        False,
        float("nan"),
        float("inf"),
        float("-inf"),
        "5",
        None,
    ],
)
def test_runner_rejects_invalid_interval(
    session_factory,
    reconciliation_service,
    interval,
):
    with pytest.raises(
        ValueError,
        match="Invalid recovery polling interval",
    ):
        RecoveryRunner(
            session_factory=session_factory,
            reconciliation_service=reconciliation_service,
            interval_seconds=interval,
        )


@pytest.mark.parametrize(
    "batch_size",
    [
        -1,
        0,
        101,
        True,
        False,
        1.5,
        "10",
        None,
    ],
)
def test_runner_rejects_invalid_batch_size(
    session_factory,
    reconciliation_service,
    batch_size,
):
    with pytest.raises(
        ValueError,
        match="Invalid recovery candidate batch size",
    ):
        RecoveryRunner(
            session_factory=session_factory,
            reconciliation_service=reconciliation_service,
            batch_size=batch_size,
        )


def test_runner_uses_default_batch_size(
    session_factory,
    reconciliation_service,
    repository,
):
    runner = RecoveryRunner(
        session_factory=session_factory,
        reconciliation_service=reconciliation_service,
    )

    runner.run_once(Event())

    repository.list_pending_recovery_ids.assert_called_once_with(
        limit=10,
        after_id=None,
    )


def test_runner_does_not_query_after_shutdown(
    runner,
    session_factory,
    reconciliation_service,
):
    stop_event = Event()
    stop_event.set()

    runner.run_once(stop_event)

    session_factory.assert_not_called()

    reconciliation_service.reconcile.assert_not_called()


def test_runner_handles_empty_batch(
    runner,
    session,
    repository,
    reconciliation_service,
):
    runner.run_once(Event())

    repository.list_pending_recovery_ids.assert_called_once_with(
        limit=2,
        after_id=None,
    )

    session.close.assert_called_once_with()

    session.commit.assert_not_called()

    reconciliation_service.reconcile.assert_not_called()


def test_runner_closes_session_before_reconciliation(
    runner,
    session,
    repository,
    reconciliation_service,
):
    execution_id = UUID(int=1)

    repository.list_pending_recovery_ids.return_value = [
        execution_id,
    ]

    def reconcile(candidate_id):
        session.close.assert_called_once_with()

        assert candidate_id == execution_id

        return "succeeded"

    reconciliation_service.reconcile.side_effect = reconcile

    runner.run_once(Event())

    reconciliation_service.reconcile.assert_called_once_with(
        execution_id,
    )

    session.commit.assert_not_called()


def test_runner_advances_and_wraps_cursor(
    runner,
    repository,
    reconciliation_service,
):
    first = UUID(int=1)
    second = UUID(int=2)
    third = UUID(int=3)

    repository.list_pending_recovery_ids.side_effect = [
        [first, second],
        [third],
        [first, second],
    ]

    stop_event = Event()

    runner.run_once(stop_event)
    runner.run_once(stop_event)
    runner.run_once(stop_event)

    calls = repository.list_pending_recovery_ids.call_args_list

    assert [call.kwargs for call in calls] == [
        {"limit": 2, "after_id": None},
        {"limit": 2, "after_id": second},
        {"limit": 2, "after_id": None},
    ]

    assert [
        call.args[0] for call in reconciliation_service.reconcile.call_args_list
    ] == [
        first,
        second,
        third,
        first,
        second,
    ]


def test_runner_wraps_after_empty_final_page(
    runner,
    repository,
):
    first = UUID(int=1)
    second = UUID(int=2)

    repository.list_pending_recovery_ids.side_effect = [
        [first, second],
        [],
        [],
    ]

    stop_event = Event()

    runner.run_once(stop_event)
    runner.run_once(stop_event)
    runner.run_once(stop_event)

    assert [
        call.kwargs["after_id"]
        for call in repository.list_pending_recovery_ids.call_args_list
    ] == [
        None,
        second,
        None,
    ]


def test_runner_stops_between_candidates(
    runner,
    repository,
    reconciliation_service,
):
    first = UUID(int=1)
    second = UUID(int=2)

    repository.list_pending_recovery_ids.return_value = [
        first,
        second,
    ]

    stop_event = Event()

    def reconcile(execution_id):
        stop_event.set()
        return "succeeded"

    reconciliation_service.reconcile.side_effect = reconcile

    runner.run_once(stop_event)

    reconciliation_service.reconcile.assert_called_once_with(
        first,
    )

    repository.list_pending_recovery_ids.return_value = []

    runner.run_once(Event())

    assert repository.list_pending_recovery_ids.call_args.kwargs["after_id"] == first


@pytest.mark.parametrize(
    "outcome",
    [
        "waiting_for_window",
        "waiting_for_retry",
        "in_progress",
        "interrupted",
        "retry",
        "succeeded",
        "indeterminate",
        "manual_review",
    ],
)
def test_runner_handles_reconciliation_outcomes(
    runner,
    repository,
    reconciliation_service,
    outcome,
):
    execution_id = UUID(int=1)

    repository.list_pending_recovery_ids.return_value = [
        execution_id,
    ]

    reconciliation_service.reconcile.return_value = outcome

    runner.run_once(Event())

    reconciliation_service.reconcile.assert_called_once_with(
        execution_id,
    )


@pytest.mark.parametrize(
    "error",
    [
        LookupError("Sensitive lookup details"),
        SQLAlchemyError("Sensitive database details"),
        ExecutionSafetyError("execution_not_pending_recovery"),
        ExecutionSafetyError("invalid_recovery_context"),
    ],
)
def test_runner_isolates_candidate_failures(
    runner,
    repository,
    reconciliation_service,
    caplog,
    error,
):
    first = UUID(int=1)
    second = UUID(int=2)

    repository.list_pending_recovery_ids.return_value = [
        first,
        second,
    ]

    reconciliation_service.reconcile.side_effect = [
        error,
        "succeeded",
    ]

    runner.run_once(Event())

    assert [
        call.args[0] for call in reconciliation_service.reconcile.call_args_list
    ] == [
        first,
        second,
    ]

    assert "Sensitive" not in caplog.text

    assert any(record.levelname == "WARNING" for record in caplog.records)


def test_runner_propagates_unexpected_programming_errors(
    runner,
    repository,
    reconciliation_service,
):
    repository.list_pending_recovery_ids.return_value = [
        UUID(int=1),
        UUID(int=2),
    ]

    reconciliation_service.reconcile.side_effect = RuntimeError(
        "Unexpected programming failure",
    )

    with pytest.raises(
        RuntimeError,
        match="Unexpected programming failure",
    ):
        runner.run_once(Event())

    assert reconciliation_service.reconcile.call_count == 1


def test_runner_propagates_discovery_database_failure(
    runner,
    repository,
    session,
    reconciliation_service,
):
    repository.list_pending_recovery_ids.side_effect = SQLAlchemyError(
        "Synthetic query failure"
    )

    with pytest.raises(SQLAlchemyError):
        runner.run_once(Event())

    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()

    reconciliation_service.reconcile.assert_not_called()


def test_runner_forever_respects_initial_shutdown(
    runner,
    session_factory,
):
    stop_event = Event()
    stop_event.set()

    runner.run_forever(stop_event)

    session_factory.assert_not_called()


def test_runner_forever_waits_between_cycles(
    runner,
    repository,
):
    stop_event = Mock(spec=Event)

    stop_event.is_set.return_value = False

    stop_event.wait.side_effect = [
        False,
        True,
    ]

    runner.run_forever(stop_event)

    assert repository.list_pending_recovery_ids.call_count == 2

    assert [call.args for call in stop_event.wait.call_args_list] == [
        (5.0,),
        (5.0,),
    ]


def test_runner_forever_recovers_from_database_failure(
    runner,
    repository,
    caplog,
):
    repository.list_pending_recovery_ids.side_effect = [
        SQLAlchemyError("Sensitive connection information"),
        [],
    ]

    stop_event = Mock(spec=Event)

    stop_event.is_set.return_value = False

    stop_event.wait.side_effect = [
        False,
        True,
    ]

    runner.run_forever(stop_event)

    assert repository.list_pending_recovery_ids.call_count == 2

    assert stop_event.wait.call_count == 2

    assert "Sensitive connection information" not in caplog.text

    assert any(record.levelname == "WARNING" for record in caplog.records)
