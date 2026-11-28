from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "status": "healthy",
                    "service": "opspilot-api",
                }
            ]
        }
    )

    status: Literal["healthy"]
    service: Literal["opspilot-api"]
