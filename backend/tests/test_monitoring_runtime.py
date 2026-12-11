import runpy
import signal
from contextlib import nullcontext
from threading import Event
from unittest.mock import MagicMock, Mock, call, patch

import pytest
from pydantic import SecretStr, ValidationError

from app.core.database_config import DatabaseSettings
from app.monitoring import runtime
from app.monitoring.runtime import (
    MonitoringSettings,
    main,
    run_monitoring,
)
from app.observability.loki import LokiClient
from app.observability.metrics import MetricsCollector


@pytest.fixture
def database_settings():
    return DatabaseSettings(
        host="127.0.0.1",
        port=5433,
        database="opspilot",
        username="opspilot_app",
        app_password="test-password",
        _env_file=None,
    )


def test_monitoring_configuration_defaults(monkeypatch):
    monkeypatch.delenv(
        "OPSPILOT_MONITOR_INTERVAL_SECONDS",
        raising=False,
    )

    monkeypatch.delenv(
        "OPSPILOT_MONITOR_HTTP_TIMEOUT_SECONDS",
        raising=False,
    )

    settings = MonitoringSettings(_env_file=None)

    assert settings.interval_seconds == 15.0
    assert settings.http_timeout_seconds == 5.0


def test_monitoring_configuration_environment_overrides(
    monkeypatch,
):
    monkeypatch.setenv(
        "OPSPILOT_MONITOR_INTERVAL_SECONDS",
        "30",
    )

    monkeypatch.setenv(
        "OPSPILOT_MONITOR_HTTP_TIMEOUT_SECONDS",
        "8",
    )

    settings = MonitoringSettings(_env_file=None)

    assert settings.interval_seconds == 30.0
    assert settings.http_timeout_seconds == 8.0


@pytest.mark.parametrize(
    "variable, value",
    [
        ("INTERVAL_SECONDS", "0"),
        ("INTERVAL_SECONDS", "301"),
        ("INTERVAL_SECONDS", "nan"),
        ("HTTP_TIMEOUT_SECONDS", "0"),
        ("HTTP_TIMEOUT_SECONDS", "11"),
        ("HTTP_TIMEOUT_SECONDS", "inf"),
    ],
)
def test_invalid_monitoring_configuration_is_rejected(
    monkeypatch,
    variable,
    value,
):
    monkeypatch.setenv(
        f"OPSPILOT_MONITOR_{variable}",
        value,
    )

    with pytest.raises(ValidationError):
        MonitoringSettings(_env_file=None)


@pytest.mark.parametrize("network", ["host", "compose"])
@pytest.mark.parametrize("fails", [False, True])
def test_runtime_wires_dependencies_and_releases_resources(
    database_settings,
    fails,
    network,
    monkeypatch,
):

    monkeypatch.setenv(
        "OPSPILOT_SERVICE_NETWORK",
        network,
    )

    prometheus_url = (
        "http://prometheus:9090" if network == "compose" else "http://127.0.0.1:9090"
    )

    loki_url = "http://loki:3100" if network == "compose" else "http://127.0.0.1:3100"
    settings = MonitoringSettings(
        interval_seconds=30.0,
        http_timeout_seconds=8.0,
        _env_file=None,
    )

    stop_event = Event()

    engine = Mock()
    session_factory = Mock()

    prometheus_http = MagicMock()
    loki_http = MagicMock()

    prometheus_http.__enter__.return_value = prometheus_http

    loki_http.__enter__.return_value = loki_http

    with (
        patch.object(
            runtime,
            "create_database_engine",
            return_value=engine,
        ) as create_engine,
        patch.object(
            runtime,
            "create_session_factory",
            return_value=session_factory,
        ) as create_factory,
        patch.object(
            runtime.httpx,
            "Client",
            side_effect=[prometheus_http, loki_http],
        ) as create_http_client,
        patch.object(
            runtime,
            "MonitoringCycle",
        ) as cycle_class,
        patch.object(
            runtime,
            "MonitoringRunner",
        ) as runner_class,
    ):
        runner = runner_class.return_value

        if fails:
            runner.run_forever.side_effect = RuntimeError("Monitoring failed")

        expectation = (
            pytest.raises(
                RuntimeError,
                match="Monitoring failed",
            )
            if fails
            else nullcontext()
        )

        with expectation:
            run_monitoring(
                settings=settings,
                database_settings=database_settings,
                stop_event=stop_event,
            )

        create_engine.assert_called_once_with(database_settings)

        create_factory.assert_called_once_with(engine)

        assert create_http_client.call_args_list == [
            call(
                base_url=prometheus_url,
                timeout=8.0,
                trust_env=False,
            ),
            call(
                base_url=loki_url,
                timeout=8.0,
                trust_env=False,
            ),
        ]

        cycle_class.assert_called_once()

        dependencies = cycle_class.call_args.kwargs

        assert isinstance(
            dependencies["metrics_collector"],
            MetricsCollector,
        )

        assert isinstance(
            dependencies["loki_client"],
            LokiClient,
        )

        assert dependencies["session_factory"] is session_factory

        assert dependencies["interval_seconds"] == settings.interval_seconds

        runner_class.assert_called_once_with(
            cycle=cycle_class.return_value,
            interval_seconds=30.0,
        )

        runner.run_forever.assert_called_once_with(stop_event)

        prometheus_http.__exit__.assert_called_once()
        loki_http.__exit__.assert_called_once()

        engine.dispose.assert_called_once_with()


def test_missing_database_password_prevents_startup(
    database_settings,
):
    settings = MonitoringSettings(_env_file=None)

    invalid_database_settings = database_settings.model_copy(
        update={"app_password": SecretStr("")}
    )

    with patch.object(
        runtime,
        "create_database_engine",
    ) as create_engine:
        with pytest.raises(ValueError):
            run_monitoring(
                settings=settings,
                database_settings=invalid_database_settings,
                stop_event=Event(),
            )

    create_engine.assert_not_called()


@pytest.mark.parametrize(
    "fails",
    [False, True],
)
def test_main_registers_and_restores_shutdown_handlers(
    database_settings,
    fails,
):
    settings = MonitoringSettings(_env_file=None)

    with (
        patch.object(
            runtime,
            "MonitoringSettings",
            return_value=settings,
        ),
        patch.object(
            runtime,
            "DatabaseSettings",
            return_value=database_settings,
        ),
        patch.object(
            runtime,
            "configure_logging",
        ) as configure_logging,
        patch.object(
            runtime.signal,
            "signal",
            return_value=signal.SIG_DFL,
        ) as register_signal,
        patch.object(
            runtime,
            "run_monitoring",
        ) as run,
    ):

        def simulate_runtime(**kwargs):
            stop_event = kwargs["stop_event"]

            assert isinstance(stop_event, Event)
            assert not stop_event.is_set()

            handler = register_signal.call_args_list[0].args[1]

            handler(signal.SIGINT, None)

            assert stop_event.is_set()

            if fails:
                raise RuntimeError("Monitoring failed")

        run.side_effect = simulate_runtime

        expectation = (
            pytest.raises(
                RuntimeError,
                match="Monitoring failed",
            )
            if fails
            else nullcontext()
        )

        with expectation:
            main()

        configure_logging.assert_called_once()

        assert configure_logging.call_args.kwargs["service_name"] == "opspilot-monitor"

        run.assert_called_once()

        arguments = run.call_args.kwargs

        assert arguments["settings"] is settings

        assert arguments["database_settings"] is database_settings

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


def test_monitoring_module_entrypoint():
    with patch.object(runtime, "main") as entrypoint:
        runpy.run_module(
            "app.monitoring",
            run_name="__main__",
        )

    entrypoint.assert_called_once_with()
