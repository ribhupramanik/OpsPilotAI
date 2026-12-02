import httpx
import pytest

from app.observability.prometheus import (
    PrometheusClient,
    PrometheusQueryError,
)

QUERY = 'up{job="demo-api"}'
TIMESTAMP = 1796126400.0


def vector_response(results):
    return {
        "status": "success",
        "data": {
            "resultType": "vector",
            "result": results,
        },
    }


def test_instant_query_returns_typed_samples():
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/api/v1/query"
        assert request.url.params["query"] == QUERY
        assert float(request.url.params["time"]) == TIMESTAMP

        return httpx.Response(
            200,
            json=vector_response(
                [
                    {
                        "metric": {
                            "job": "demo-api",
                            "instance": "demo-api:8000",
                        },
                        "value": [TIMESTAMP, "1"],
                    },
                    {
                        "metric": {
                            "job": "demo-api",
                            "instance": "demo-api:8001",
                        },
                        "value": [TIMESTAMP, "0"],
                    },
                ]
            ),
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        samples = client.query_instant(
            QUERY,
            evaluation_time=TIMESTAMP,
        )

    assert len(samples) == 2

    assert samples[0].labels == {
        "job": "demo-api",
        "instance": "demo-api:8000",
    }

    assert samples[0].timestamp == TIMESTAMP
    assert samples[0].value == 1.0
    assert isinstance(samples[0].value, float)

    assert samples[1].value == 0.0


def test_instant_query_returns_empty_result():
    def handler(request):
        assert "time" not in request.url.params

        return httpx.Response(
            200,
            json=vector_response([]),
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        assert client.query_instant(QUERY) == []


@pytest.mark.parametrize(
    "value",
    ["NaN", "+Inf", "-Inf"],
)
def test_non_finite_samples_are_unavailable(value):
    def handler(request):
        return httpx.Response(
            200,
            json=vector_response(
                [
                    {
                        "metric": {"job": "demo-api"},
                        "value": [TIMESTAMP, value],
                    }
                ]
            ),
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        samples = client.query_instant(QUERY)

    assert len(samples) == 1
    assert samples[0].value is None


@pytest.mark.parametrize(
    "payload",
    [
        {
            "status": "error",
            "errorType": "execution",
            "error": "Query failed",
        },
        {
            "status": "success",
            "data": {
                "resultType": "scalar",
                "result": [TIMESTAMP, "1"],
            },
        },
        vector_response("invalid"),
        vector_response(
            [
                {
                    "metric": {},
                    "value": ["invalid", "1"],
                }
            ]
        ),
        vector_response(
            [
                {
                    "metric": {},
                    "value": [TIMESTAMP, "invalid"],
                }
            ]
        ),
        vector_response(
            [
                {
                    "metric": {},
                    "value": [TIMESTAMP],
                }
            ]
        ),
    ],
)
def test_invalid_prometheus_responses_are_rejected(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        with pytest.raises(PrometheusQueryError):
            client.query_instant(QUERY)


@pytest.mark.parametrize("status_code", [400, 503])
def test_http_failure_raises_query_error(status_code):
    def handler(request):
        return httpx.Response(
            status_code,
            json={"status": "error"},
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        with pytest.raises(PrometheusQueryError):
            client.query_instant(QUERY)


def test_transport_failure_raises_query_error():
    def handler(request):
        raise httpx.ConnectError(
            "Connection refused",
            request=request,
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        with pytest.raises(PrometheusQueryError):
            client.query_instant(QUERY)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        vector_response([{"metric": [], "value": [TIMESTAMP, "1"]}]),
        vector_response([{"metric": {"job": 123}, "value": [TIMESTAMP, "1"]}]),
        vector_response([{"metric": {}, "value": [True, "1"]}]),
        vector_response([{"metric": {}, "value": [TIMESTAMP, 1]}]),
        vector_response([{"metric": {}, "value": {"timestamp": TIMESTAMP}}]),
        vector_response([{"metric": {}, "histogram": [TIMESTAMP, {}]}]),
        {
            **vector_response([]),
            "warnings": ["Incomplete query result"],
        },
        {
            **vector_response([]),
            "infos": ["Potential query issue"],
        },
    ],
)
def test_additional_invalid_responses_are_rejected(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        with pytest.raises(PrometheusQueryError):
            client.query_instant(QUERY)


def test_invalid_json_response_is_rejected():
    def handler(request):
        return httpx.Response(
            200,
            content=b"invalid JSON",
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        with pytest.raises(PrometheusQueryError):
            client.query_instant(QUERY)


def test_non_finite_timestamp_is_rejected():
    def handler(request):
        return httpx.Response(
            200,
            content=(
                b'{"status":"success","data":'
                b'{"resultType":"vector","result":'
                b'[{"metric":{},"value":[1e999,"1"]}]}}'
            ),
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        with pytest.raises(PrometheusQueryError):
            client.query_instant(QUERY)


def test_empty_annotations_are_accepted():
    def handler(request):
        return httpx.Response(
            200,
            json={
                **vector_response([]),
                "warnings": [],
                "infos": [],
            },
        )

    with httpx.Client(
        base_url="http://prometheus:9090",
        transport=httpx.MockTransport(handler),
    ) as http_client:
        client = PrometheusClient(http_client)

        assert client.query_instant(QUERY) == []
