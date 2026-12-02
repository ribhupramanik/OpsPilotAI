import math
from dataclasses import dataclass

import httpx


class PrometheusQueryError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PrometheusSample:
    labels: dict[str, str]
    timestamp: float
    value: float | None


class PrometheusClient:
    def __init__(self, http_client: httpx.Client) -> None:
        self._http_client = http_client

    def query_instant(
        self,
        query: str,
        *,
        evaluation_time: float | None = None,
    ) -> list[PrometheusSample]:
        params: dict[str, str | float] = {"query": query}

        if evaluation_time is not None:
            params["time"] = evaluation_time

        try:
            response = self._http_client.get(
                "/api/v1/query",
                params=params,
            )

            response.raise_for_status()

        except httpx.HTTPError as exc:
            raise PrometheusQueryError("Prometheus request failed") from exc

        try:
            payload = response.json()

            if not isinstance(payload, dict) or payload.get("status") != "success":
                raise ValueError("Unsuccessful query")

            if payload.get("warnings") or payload.get("infos"):
                raise ValueError("Query returned annotations")

            data = payload["data"]

            if data["resultType"] != "vector":
                raise ValueError("Expected an instant vector")

            results = data["result"]

            if not isinstance(results, list):
                raise ValueError("Invalid vector results")

            return [self._parse_sample(result) for result in results]

        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise PrometheusQueryError("Invalid Prometheus response") from exc

    @staticmethod
    def _parse_sample(result: dict) -> PrometheusSample:
        labels = result["metric"]

        if not isinstance(labels, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in labels.items()
        ):
            raise ValueError("Invalid metric labels")

        raw_sample = result["value"]

        if not isinstance(raw_sample, list) or len(raw_sample) != 2:
            raise ValueError("Invalid metric sample")

        raw_timestamp, raw_value = raw_sample

        if (
            isinstance(raw_timestamp, bool)
            or not isinstance(raw_timestamp, (int, float))
            or not math.isfinite(raw_timestamp)
        ):
            raise ValueError("Invalid sample timestamp")

        if not isinstance(raw_value, str):
            raise ValueError("Invalid sample value")

        value = float(raw_value)

        return PrometheusSample(
            labels=labels,
            timestamp=float(raw_timestamp),
            value=value if math.isfinite(value) else None,
        )
