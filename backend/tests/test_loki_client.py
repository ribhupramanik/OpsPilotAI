import httpx
import pytest

from app.observability.loki import (
    LokiClient,
    LokiLogEntry,
    LokiQueryError,
)

QUERY = '{service="demo-api",environment="sandbox"}'
START_NS = 1796190300000000000
END_NS = 1796190400000000000

FIRST_TIMESTAMP = START_NS + 123456789
SECOND_TIMESTAMP = START_NS + 223456789
THIRD_TIMESTAMP = START_NS + 323456789


def streams_response(results):
    return {
        "status": "success",
        "data": {
            "resultType": "streams",
            "result": results,
        },
    }


def execute_query(handler, **overrides):
    parameters = {
        "start_ns": START_NS,
        "end_ns": END_NS,
        "limit": 100,
        "direction": "backward",
    }

    parameters.update(overrides)

    with httpx.Client(
        base_url="http://loki:3100",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = LokiClient(http_client)

        return client.query_range(
            QUERY,
            **parameters,
        )


@pytest.mark.parametrize(
    "direction, expected_timestamps",
    [
        (
            "forward",
            [
                FIRST_TIMESTAMP,
                SECOND_TIMESTAMP,
                THIRD_TIMESTAMP,
            ],
        ),
        (
            "backward",
            [
                THIRD_TIMESTAMP,
                SECOND_TIMESTAMP,
                FIRST_TIMESTAMP,
            ],
        ),
    ],
)
def test_query_range_returns_ordered_typed_entries(
    direction,
    expected_timestamps,
):
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/loki/api/v1/query_range"
        assert request.url.params["query"] == QUERY
        assert request.url.params["start"] == str(START_NS)
        assert request.url.params["end"] == str(END_NS)
        assert request.url.params["limit"] == "100"
        assert request.url.params["direction"] == direction

        return httpx.Response(
            200,
            json=streams_response(
                [
                    {
                        "stream": {
                            "service": "demo-api",
                            "environment": "sandbox",
                            "filename": "/var/log/demo-a.jsonl",
                        },
                        "values": [
                            [
                                str(THIRD_TIMESTAMP),
                                '{"status_code":503}',
                            ],
                            [
                                str(FIRST_TIMESTAMP),
                                '{"status_code":200}',
                            ],
                        ],
                    },
                    {
                        "stream": {
                            "service": "demo-api",
                            "environment": "sandbox",
                            "filename": "/var/log/demo-b.jsonl",
                        },
                        "values": [
                            [
                                str(SECOND_TIMESTAMP),
                                '{"status_code":500}',
                            ],
                        ],
                    },
                ]
            ),
        )

    entries = execute_query(
        handler,
        direction=direction,
    )

    assert len(entries) == 3

    assert all(isinstance(entry, LokiLogEntry) for entry in entries)

    assert [entry.timestamp_ns for entry in entries] == expected_timestamps

    assert all(isinstance(entry.timestamp_ns, int) for entry in entries)

    error_entry = next(
        entry for entry in entries if entry.timestamp_ns == THIRD_TIMESTAMP
    )

    assert error_entry.labels == {
        "service": "demo-api",
        "environment": "sandbox",
        "filename": "/var/log/demo-a.jsonl",
    }

    assert error_entry.line == '{"status_code":503}'


def test_empty_stream_result_is_supported():
    def handler(request):
        return httpx.Response(
            200,
            json=streams_response([]),
        )

    assert execute_query(handler) == []


def test_non_json_log_lines_are_preserved():
    def handler(request):
        return httpx.Response(
            200,
            json=streams_response(
                [
                    {
                        "stream": {"service": "demo-api"},
                        "values": [
                            [
                                str(FIRST_TIMESTAMP),
                                "Downstream connection failed",
                            ]
                        ],
                    }
                ]
            ),
        )

    entries = execute_query(handler)

    assert len(entries) == 1

    assert entries[0].line == ("Downstream connection failed")


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {
            "status": "error",
            "error": "Query failed",
        },
        {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [],
            },
        },
        streams_response("invalid"),
        streams_response(
            [
                {
                    "values": [],
                }
            ]
        ),
        streams_response(
            [
                {
                    "stream": {"service": 123},
                    "values": [],
                }
            ]
        ),
        streams_response(
            [
                {
                    "stream": {},
                    "values": "invalid",
                }
            ]
        ),
        streams_response(
            [
                {
                    "stream": {},
                    "values": [[str(FIRST_TIMESTAMP)]],
                }
            ]
        ),
        streams_response(
            [
                {
                    "stream": {},
                    "values": [[FIRST_TIMESTAMP, "log"]],
                }
            ]
        ),
        streams_response(
            [
                {
                    "stream": {},
                    "values": [["invalid", "log"]],
                }
            ]
        ),
        streams_response(
            [
                {
                    "stream": {},
                    "values": [[str(FIRST_TIMESTAMP), 123]],
                }
            ]
        ),
    ],
)
def test_invalid_loki_responses_are_rejected(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    with pytest.raises(LokiQueryError):
        execute_query(handler)


def test_invalid_json_response_is_rejected():
    def handler(request):
        return httpx.Response(
            200,
            content=b"invalid JSON",
        )

    with pytest.raises(LokiQueryError):
        execute_query(handler)


@pytest.mark.parametrize("status_code", [400, 503])
def test_http_failure_raises_query_error(status_code):
    def handler(request):
        return httpx.Response(
            status_code,
            content=b"Query failed",
        )

    with pytest.raises(LokiQueryError):
        execute_query(handler)


def test_transport_failure_raises_query_error():
    def handler(request):
        raise httpx.ConnectError(
            "Connection refused",
            request=request,
        )

    with pytest.raises(LokiQueryError):
        execute_query(handler)


@pytest.mark.parametrize(
    "overrides",
    [
        {"start_ns": -1},
        {"start_ns": END_NS},
        {"end_ns": START_NS - 1},
        {"start_ns": True},
        {"limit": 0},
        {"limit": -1},
        {"limit": 1001},
        {"direction": "invalid"},
    ],
)
def test_invalid_query_parameters_are_rejected(overrides):
    def handler(request):
        pytest.fail("Invalid parameters must not reach Loki")

    with pytest.raises(ValueError):
        execute_query(handler, **overrides)
