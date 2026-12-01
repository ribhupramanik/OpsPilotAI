import os

from fastapi import FastAPI

from app.core.logging import configure_logging
from app.demo.main import create_demo_app


def create_runtime_app() -> FastAPI:
    configure_logging(
        os.getenv("OPSPILOT_LOG_LEVEL", "INFO"),
        service_name="demo-api",
        log_file=os.getenv("OPSPILOT_DEMO_LOG_FILE") or None,
    )

    return create_demo_app(
        fault_token=os.getenv("OPSPILOT_DEMO_FAULT_TOKEN"),
    )
