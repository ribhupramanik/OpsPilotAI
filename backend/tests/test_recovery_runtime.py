import runpy
import signal
from contextlib import nullcontext
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.core import database
from app.core.config import Settings
from app.core.database_config import DatabaseSettings
from app.remediation import recovery_runtime as runtime
from app.remediation.fault_config import FaultCaptureSettings
from app.remediation.recovery_runtime import (
    RecoverySettings,
    main,
    run_recovery,
)


@pytest.fixture(autouse=True)
def clear_recovery_environment(monkeypatch):
    for variable in (
        "INTERVAL_SECONDS",
        "BATCH_SIZE",
        "HTTP_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(
            f"OPSPILOT_RECOVERY_{variable}",
            raising=False,
        )


@pytest.fixture
def database_settings():
    return DatabaseSettings(
        app_password="test-password",
        _env_file=None,
    )


@pytest.fixture
def fault_settings():
    return FaultCaptureSettings(
        fault_token="test-fault-token",
        _env_file=None,
    )


@pytest.fixture
def settings():
    return RecoverySettings(
        interval_seconds=15.0,
        batch_size=20,
        http_timeout_seconds=8.0,
        _env_file=None,
    )


@pytest.fixture
def dependencies(monkeypatch):
    names = (
        "create_database_engine",
        "create_session_factory",
        "PrometheusClient",
        "MetricsCollector",
        "LokiClient",
        "InvestigationTools",
        "FaultControlClient",
        "ActionDispatcher",
        "RecoveryReconciliationService",
        "RecoveryRunner",
    )

    mocks = {}

    for name in names:
        dependency = Mock()
        monkeypatch.setattr(
            runtime,
            name,
            dependency,
            raising=False,
        )
        mocks[name] = dependency

    clients = [MagicMock() for _ in range(3)]

    for client in clients:
        client.__enter__.return_value = client

    http_client = Mock(side_effect=clients)

    monkeypatch.setattr(httpx, "Client", http_client)

    return SimpleNamespace(
        **mocks,
        clients=clients,
        http_client=http_client,
    )


def test_recovery_configuration_defaults():
    settings = RecoverySettings(_env_file=None)

    assert settings.interval_seconds == 5.0
    assert settings.batch_size == 10
    assert settings.http_timeout_seconds == 5.0


def test_recovery_configuration_environment_overrides(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_RECOVERY_INTERVAL_SECONDS",
        "12.5",
    )

    monkeypatch.setenv(
        "OPSPILOT_RECOVERY_BATCH_SIZE",
        "25",
    )

    monkeypatch.setenv(
        "OPSPILOT_RECOVERY_HTTP_TIMEOUT_SECONDS",
        "7",
    )

    settings = RecoverySettings(_env_file=None)

    assert settings.interval_seconds == 12.5
    assert settings.batch_size == 25
    assert settings.http_timeout_seconds == 7.0


@pytest.mark.parametrize(
    "variable,value",
    [
        ("INTERVAL_SECONDS", "0"),
        ("INTERVAL_SECONDS", "301"),
        ("INTERVAL_SECONDS", "nan"),
        ("INTERVAL_SECONDS", "inf"),
        ("BATCH_SIZE", "0"),
        ("BATCH_SIZE", "101"),
        ("BATCH_SIZE", "1.5"),
        ("BATCH_SIZE", "invalid"),
        ("HTTP_TIMEOUT_SECONDS", "0"),
        ("HTTP_TIMEOUT_SECONDS", "11"),
        ("HTTP_TIMEOUT_SECONDS", "nan"),
        ("HTTP_TIMEOUT_SECONDS", "inf"),
    ],
)
def test_recovery_configuration_rejects_invalid_values(
    monkeypatch,
    variable,
    value,
):
    monkeypatch.setenv(
        f"OPSPILOT_RECOVERY_{variable}",
        value,
    )

    with pytest.raises(ValidationError):
        RecoverySettings(_env_file=None)


@pytest.mark.parametrize(
    "interval,batch_size,timeout",
    [
        (1, 1, 1),
        (300, 100, 10),
    ],
)
def test_recovery_configuration_accepts_boundaries(
    interval,
    batch_size,
    timeout,
):
    settings = RecoverySettings(
        interval_seconds=interval,
        batch_size=batch_size,
        http_timeout_seconds=timeout,
        _env_file=None,
    )

    assert settings.interval_seconds == interval
    assert settings.batch_size == batch_size
    assert settings.http_timeout_seconds == timeout


@pytest.mark.parametrize("network", ["host", "compose"])
@pytest.mark.parametrize("fails", [False, True])
def test_recovery_runtime_wires_dependencies_and_releases_resources(
    settings,
    database_settings,
    fault_settings,
    dependencies,
    fails,
    network,
    monkeypatch,
):

    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        network,
    )

    demo_url = (
        "http://demo-api:8000" if network == "compose" else "http://127.0.0.1:8002"
    )

    prometheus_url = (
        "http://prometheus:9090" if network == "compose" else "http://127.0.0.1:9090"
    )

    loki_url = "http://loki:3100" if network == "compose" else "http://127.0.0.1:3100"
    stop_event = Event()

    engine = dependencies.create_database_engine.return_value

    session_factory = dependencies.create_session_factory.return_value

    runner = dependencies.RecoveryRunner.return_value

    if fails:
        runner.run_forever.side_effect = RuntimeError(
            "Recovery worker failed",
        )

    expectation = (
        pytest.raises(
            RuntimeError,
            match="Recovery worker failed",
        )
        if fails
        else nullcontext()
    )

    with expectation:
        run_recovery(
            settings=settings,
            database_settings=database_settings,
            fault_settings=fault_settings,
            stop_event=stop_event,
        )

    dependencies.create_database_engine.assert_called_once_with(
        database_settings,
    )

    dependencies.create_session_factory.assert_called_once_with(
        engine,
    )

    demo_http, prometheus_http, loki_http = dependencies.clients

    assert dependencies.http_client.call_args_list == [
        call(
            base_url=demo_url,
            timeout=8.0,
            trust_env=False,
            follow_redirects=False,
        ),
        call(
            base_url=prometheus_url,
            timeout=8.0,
            trust_env=False,
            follow_redirects=False,
        ),
        call(
            base_url=loki_url,
            timeout=8.0,
            trust_env=False,
            follow_redirects=False,
        ),
    ]

    dependencies.PrometheusClient.assert_called_once_with(
        prometheus_http,
    )

    prometheus_client = dependencies.PrometheusClient.return_value

    dependencies.MetricsCollector.assert_called_once_with(
        prometheus_client,
    )

    metrics_collector = dependencies.MetricsCollector.return_value

    dependencies.LokiClient.assert_called_once_with(
        loki_http,
    )

    dependencies.InvestigationTools.assert_called_once_with(
        metrics_collector=metrics_collector,
        loki_client=dependencies.LokiClient.return_value,
    )

    dependencies.FaultControlClient.assert_called_once_with(
        demo_http=demo_http,
        fault_token="test-fault-token",
    )

    dependencies.ActionDispatcher.assert_called_once_with(
        demo_http=demo_http,
        metrics_collector=metrics_collector,
        investigation_tools=(dependencies.InvestigationTools.return_value),
        fault_client=(dependencies.FaultControlClient.return_value),
        prometheus_client=prometheus_client,
    )

    dependencies.RecoveryReconciliationService.assert_called_once()

    service_arguments = dependencies.RecoveryReconciliationService.call_args.kwargs

    assert service_arguments["session_factory"] is session_factory

    assert service_arguments["dispatcher"] is (
        dependencies.ActionDispatcher.return_value
    )

    current_time = service_arguments["clock"]()

    assert current_time.utcoffset().total_seconds() == 0

    dependencies.RecoveryRunner.assert_called_once_with(
        session_factory=session_factory,
        reconciliation_service=(
            dependencies.RecoveryReconciliationService.return_value
        ),
        batch_size=20,
        interval_seconds=15.0,
    )

    runner.run_forever.assert_called_once_with(stop_event)

    for client in dependencies.clients:
        client.__exit__.assert_called_once()

    engine.dispose.assert_called_once_with()


def test_missing_database_password_prevents_recovery_startup(
    settings,
    database_settings,
    fault_settings,
    dependencies,
):
    invalid_settings = database_settings.model_copy(
        update={
            "app_password": SecretStr(""),
        },
    )

    with pytest.raises(
        ValueError,
        match="Database application password must not be blank",
    ):
        run_recovery(
            settings=settings,
            database_settings=invalid_settings,
            fault_settings=fault_settings,
            stop_event=Event(),
        )

    dependencies.create_database_engine.assert_not_called()


def test_missing_fault_token_prevents_recovery_startup(
    settings,
    database_settings,
    dependencies,
):
    fault_settings = FaultCaptureSettings(
        fault_token=None,
        _env_file=None,
    )

    with pytest.raises(
        ValueError,
        match="Recovery requires a fault control token",
    ):
        run_recovery(
            settings=settings,
            database_settings=database_settings,
            fault_settings=fault_settings,
            stop_event=Event(),
        )

    dependencies.create_database_engine.assert_not_called()


def test_recovery_runtime_disposes_engine_when_factory_fails(
    settings,
    database_settings,
    fault_settings,
    dependencies,
):
    dependencies.create_session_factory.side_effect = RuntimeError(
        "Session factory failed"
    )

    with pytest.raises(
        RuntimeError,
        match="Session factory failed",
    ):
        run_recovery(
            settings=settings,
            database_settings=database_settings,
            fault_settings=fault_settings,
            stop_event=Event(),
        )

    dependencies.http_client.assert_not_called()

    engine = dependencies.create_database_engine.return_value

    engine.dispose.assert_called_once_with()


def test_recovery_runtime_closes_clients_after_partial_initialization(
    settings,
    database_settings,
    fault_settings,
    dependencies,
):
    dependencies.http_client.side_effect = [
        dependencies.clients[0],
        dependencies.clients[1],
        RuntimeError("HTTP initialization failed"),
    ]

    with pytest.raises(
        RuntimeError,
        match="HTTP initialization failed",
    ):
        run_recovery(
            settings=settings,
            database_settings=database_settings,
            fault_settings=fault_settings,
            stop_event=Event(),
        )

    for client in dependencies.clients[:2]:
        client.__exit__.assert_called_once()

    dependencies.RecoveryRunner.assert_not_called()

    engine = dependencies.create_database_engine.return_value

    engine.dispose.assert_called_once_with()


@pytest.mark.parametrize("fails", [False, True])
def test_main_registers_and_restores_shutdown_handlers(
    monkeypatch,
    settings,
    database_settings,
    fault_settings,
    fails,
):
    monkeypatch.setattr(
        runtime,
        "RecoverySettings",
        Mock(return_value=settings),
    )

    monkeypatch.setattr(
        runtime,
        "DatabaseSettings",
        Mock(return_value=database_settings),
        raising=False,
    )

    monkeypatch.setattr(
        runtime,
        "FaultCaptureSettings",
        Mock(return_value=fault_settings),
        raising=False,
    )

    monkeypatch.setattr(
        runtime,
        "Settings",
        Mock(
            return_value=Settings(
                log_level="INFO",
                _env_file=None,
            ),
        ),
        raising=False,
    )

    configure_logging = Mock()

    monkeypatch.setattr(
        runtime,
        "configure_logging",
        configure_logging,
        raising=False,
    )

    register_signal = Mock(
        return_value=signal.SIG_DFL,
    )

    monkeypatch.setattr(
        signal,
        "signal",
        register_signal,
    )

    def simulate_runtime(**kwargs):
        stop_event = kwargs["stop_event"]

        assert isinstance(stop_event, Event)
        assert not stop_event.is_set()

        handler = register_signal.call_args_list[0].args[1]

        handler(signal.SIGINT, None)

        assert stop_event.is_set()

        if fails:
            raise RuntimeError("Recovery worker failed")

    run = Mock(side_effect=simulate_runtime)

    monkeypatch.setattr(runtime, "run_recovery", run)

    expectation = (
        pytest.raises(
            RuntimeError,
            match="Recovery worker failed",
        )
        if fails
        else nullcontext()
    )

    with expectation:
        main()

    configure_logging.assert_called_once_with(
        log_level="INFO",
        service_name="opspilot-recovery",
    )

    run.assert_called_once()

    arguments = run.call_args.kwargs

    assert arguments["settings"] is settings
    assert arguments["database_settings"] is database_settings
    assert arguments["fault_settings"] is fault_settings

    assert [item.args[0] for item in register_signal.call_args_list] == [
        signal.SIGINT,
        signal.SIGTERM,
        signal.SIGTERM,
        signal.SIGINT,
    ]

    assert register_signal.call_args_list[-2] == call(
        signal.SIGTERM,
        signal.SIG_DFL,
    )

    assert register_signal.call_args_list[-1] == call(
        signal.SIGINT,
        signal.SIG_DFL,
    )


def test_recovery_runtime_module_entrypoint(monkeypatch):
    monkeypatch.setenv(
        "OPSPILOT_POSTGRES_APP_PASSWORD",
        "test-password",
    )

    monkeypatch.setenv(
        "OPSPILOT_DEMO_FAULT_TOKEN",
        "test-fault-token",
    )

    monkeypatch.setattr(
        signal,
        "signal",
        Mock(return_value=signal.SIG_DFL),
    )

    from app.core import logging as application_logging

    monkeypatch.setattr(
        application_logging,
        "configure_logging",
        Mock(),
    )

    create_engine = Mock(
        side_effect=RuntimeError("Entrypoint reached"),
    )

    monkeypatch.setattr(
        database,
        "create_database_engine",
        create_engine,
    )

    with pytest.raises(
        RuntimeError,
        match="Entrypoint reached",
    ):
        runpy.run_path(
            runtime.__file__,
            run_name="__main__",
        )

    create_engine.assert_called_once()
