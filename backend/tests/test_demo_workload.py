import json
import runpy
import sys
from http.client import HTTPException
from unittest.mock import MagicMock, call

import pytest

from app.demo.workload import main, request_order, run_workload


@pytest.mark.parametrize("status", [200, 500, 503])
def test_request_order_returns_http_status(monkeypatch, status):
    connection = MagicMock()
    response = connection.getresponse.return_value
    response.status = status

    factory = MagicMock(return_value=connection)

    monkeypatch.setattr(
        "app.demo.workload.HTTPConnection",
        factory,
    )

    assert request_order(1001) == status

    factory.assert_called_once_with(
        "demo-api",
        8000,
        timeout=3,
    )

    connection.request.assert_called_once_with(
        "GET",
        "/orders/1001",
    )

    response.read.assert_called_once_with()
    connection.close.assert_called_once_with()


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("Request timed out"),
        HTTPException("Invalid HTTP response"),
    ],
)
def test_request_order_handles_transport_failure(
    monkeypatch,
    error,
):
    connection = MagicMock()
    connection.request.side_effect = error

    monkeypatch.setattr(
        "app.demo.workload.HTTPConnection",
        MagicMock(return_value=connection),
    )

    assert request_order(1001) is None

    connection.close.assert_called_once_with()


def test_workload_records_responses_and_continues_after_failure(
    monkeypatch,
):
    request = MagicMock(
        side_effect=[200, 500, None, 503, 200],
    )

    sleep = MagicMock()

    monkeypatch.setattr(
        "app.demo.workload.request_order",
        request,
    )

    monkeypatch.setattr(
        "app.demo.workload.sleep",
        sleep,
    )

    result = run_workload(
        request_count=5,
        interval=0.25,
    )

    assert result == {
        "requests": 5,
        "status_codes": {
            200: 2,
            500: 1,
            503: 1,
        },
        "transport_errors": 1,
    }

    assert request.call_args_list == [
        call(1001),
        call(1002),
        call(1001),
        call(1002),
        call(1001),
    ]

    assert sleep.call_args_list == [
        call(0.25),
        call(0.25),
        call(0.25),
        call(0.25),
    ]


@pytest.mark.parametrize(
    ("request_count", "interval"),
    [
        (0, 0.25),
        (10001, 0.25),
        (1, 0),
        (1, float("nan")),
    ],
)
def test_workload_rejects_invalid_configuration(
    request_count,
    interval,
):
    with pytest.raises(ValueError):
        run_workload(
            request_count=request_count,
            interval=interval,
        )


def test_workload_module_entrypoint(monkeypatch, capsys):
    workload = MagicMock(
        return_value={
            "requests": 4,
            "status_codes": {200: 4},
            "transport_errors": 0,
        },
    )

    monkeypatch.setattr(
        "app.demo.workload.run_workload",
        workload,
    )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "app.demo",
            "--requests",
            "4",
            "--interval",
            "0.1",
        ],
    )

    runpy.run_module(
        "app.demo",
        run_name="__main__",
    )

    workload.assert_called_once_with(
        request_count=4,
        interval=0.1,
    )

    assert json.loads(capsys.readouterr().out) == {
        "requests": 4,
        "status_codes": {"200": 4},
        "transport_errors": 0,
    }


def test_workload_cli_rejects_invalid_configuration():
    with pytest.raises(SystemExit) as error:
        main(["--requests", "0"])

    assert error.value.code == 2
