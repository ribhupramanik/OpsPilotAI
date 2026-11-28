import json
import logging
from datetime import UTC, datetime

ALLOWED_CONTEXT_FIELDS = (
    "event",
    "request_id",
    "method",
    "path",
    "status_code",
    "duration_ms",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        timestamp = (
            datetime.fromtimestamp(record.created, tz=UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )

        payload = {
            "timestamp": timestamp,
            "level": record.levelname,
            "service": "opspilot-api",
            "logger": record.name,
            "message": record.getMessage(),
        }

        for field in ALLOWED_CONTEXT_FIELDS:
            if hasattr(record, field):
                payload[field] = getattr(record, field)

        return json.dumps(payload, ensure_ascii=False)
