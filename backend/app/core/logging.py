import json
import logging
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler

from app.core.log_sanitization import (
    sanitize_context_value,
    sanitize_text,
)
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
    def __init__(
        self,
        *,
        service_name: str = "opspilot-api",
    ) -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        timestamp = (
            datetime.fromtimestamp(record.created, tz=UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )

        payload = {
            "timestamp": timestamp,
            "level": record.levelname,
            "service": sanitize_text(self.service_name),
            "logger": sanitize_text(record.name),
            "message": sanitize_text(record.getMessage()),
        }

        for field in ALLOWED_CONTEXT_FIELDS:
            value = getattr(record, field, None)
            sanitized_value = sanitize_context_value(field, value)

            if sanitized_value is not None:
                payload[field] = sanitized_value

        request_id = get_request_id()

        if request_id is not None:
            payload["request_id"] = sanitize_text(request_id)

        return json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
        )


def configure_logging(
    log_level: str = "INFO",
    *,
    service_name: str = "opspilot-api",
    log_file: str | None = None,
) -> None:
    logger = logging.getLogger("opspilot")
    logger.setLevel(log_level)
    logger.propagate = False

    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    formatter = JsonFormatter(
        service_name=service_name,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)
    handler.setFormatter(formatter)

    logger.addHandler(handler)

    if log_file is not None:
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )

        file_handler.setLevel(log_level)
        file_handler.setFormatter(formatter)

        logger.addHandler(file_handler)
