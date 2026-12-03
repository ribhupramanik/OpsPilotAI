from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents.schemas import DetailedText, EvidenceIdentifier

RemediationActionType = Literal[
    "check_service_health",
    "inspect_service_metrics",
    "inspect_service_logs",
    "reset_demo_fault",
]

RemediationTarget = Literal["demo-api"]


class RemediationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: RemediationActionType

    target_service: RemediationTarget

    reason: DetailedText

    evidence_ids: list[EvidenceIdentifier] = Field(
        min_length=1,
        max_length=20,
    )

    @model_validator(mode="after")
    def validate_evidence_ids(self) -> Self:
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Duplicate evidence identifiers")

        return self
