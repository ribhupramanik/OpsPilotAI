from dataclasses import dataclass
from typing import Literal

import httpx


class LokiQueryError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class LokiLogEntry:
    labels: dict[str, str]
    timestamp_ns: int
    line: str


class LokiClient:
    def __init__(self, http_client: httpx.Client) -> None:
        self._http_client = http_client

    def query_range(
        self,
        query: str,
        *,
        start_ns: int,
        end_ns: int,
        limit: int = 100,
        direction: Literal["forward", "backward"] = "backward",
    ) -> list[LokiLogEntry]:
        self._validate_parameters(
            start_ns,
            end_ns,
            limit,
            direction,
        )

        params = {
            "query": query,
            "start": str(start_ns),
            "end": str(end_ns),
            "limit": str(limit),
            "direction": direction,
        }

        try:
            response = self._http_client.get(
                "/loki/api/v1/query_range",
                params=params,
            )

            response.raise_for_status()

        except httpx.HTTPError as exc:
            raise LokiQueryError("Loki request failed") from exc

        try:
            payload = response.json()

            if not isinstance(payload, dict) or payload.get("status") != "success":
                raise ValueError("Unsuccessful query")

            data = payload["data"]

            if data["resultType"] != "streams":
                raise ValueError("Expected log streams")

            results = data["result"]

            if not isinstance(results, list):
                raise ValueError("Invalid stream results")

            entries = []

            for stream in results:
                entries.extend(self._parse_stream(stream))

            return sorted(
                entries,
                key=lambda entry: entry.timestamp_ns,
                reverse=direction == "backward",
            )

        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise LokiQueryError("Invalid Loki response") from exc

    @staticmethod
    def _validate_parameters(
        start_ns: int,
        end_ns: int,
        limit: int,
        direction: str,
    ) -> None:
        if (
            type(start_ns) is not int
            or type(end_ns) is not int
            or start_ns < 0
            or end_ns <= start_ns
        ):
            raise ValueError("Invalid query time range")

        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Query limit must be between 1 and 1000")

        if direction not in ("forward", "backward"):
            raise ValueError("Invalid query direction")

    @staticmethod
    def _parse_stream(stream: dict) -> list[LokiLogEntry]:
        labels = stream["stream"]

        if not isinstance(labels, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in labels.items()
        ):
            raise ValueError("Invalid stream labels")

        values = stream["values"]

        if not isinstance(values, list):
            raise ValueError("Invalid stream values")

        entries = []

        for value in values:
            if not isinstance(value, list) or len(value) != 2:
                raise ValueError("Invalid log entry")

            raw_timestamp, line = value

            if (
                not isinstance(raw_timestamp, str)
                or not raw_timestamp.isascii()
                or not raw_timestamp.isdecimal()
            ):
                raise ValueError("Invalid log timestamp")

            if not isinstance(line, str):
                raise ValueError("Invalid log line")

            entries.append(
                LokiLogEntry(
                    labels=labels.copy(),
                    timestamp_ns=int(raw_timestamp),
                    line=line,
                )
            )

        return entries
