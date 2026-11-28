import json
import logging
import sys
from datetime import UTC, datetime

from app.core.request_context import get_request_id

ALLOWED_CONTEXT_FIELDS = (
    "event",
    "request_id",
    "method",
    "path",
    "status_code",
    "duration_ms",
    "error_type",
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

        request_id = get_request_id()

        if request_id is not None:
            payload["request_id"] = request_id

        return json.dumps(payload, ensure_ascii=False)


def configure_logging(log_level: str = "INFO") -> None:
    logger = logging.getLogger("opspilot")
    logger.setLevel(log_level)
    logger.propagate = False

    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)
    handler.setFormatter(JsonFormatter())

    logger.addHandler(handler)
