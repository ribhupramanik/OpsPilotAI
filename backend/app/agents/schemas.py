from collections.abc import Sequence
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.remediation.fault_client import FaultState

IncidentKind = Literal[
    "target_unavailable",
    "elevated_error_rate",
    "high_latency",
]

IncidentSeverity = Literal[
    "low",
    "medium",
    "high",
    "critical",
]

EvidenceSource = Literal[
    "prometheus",
    "loki",
]

ConfidenceLevel = Literal[
    "low",
    "medium",
    "high",
]

ReportStatus = Literal[
    "completed",
    "insufficient_evidence",
]

EvidenceIdentifier = Annotated[
    str,
    StringConstraints(
        pattern=r"^E[1-9][0-9]{0,5}$",
        max_length=7,
    ),
]

ShortText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=500,
    ),
]

DetailedText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=2000,
    ),
]


class IncidentContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: UUID

    service_name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=100,
        ),
    ]

    incident_kind: IncidentKind

    severity: IncidentSeverity

    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=255,
        ),
    ]

    first_observed_at: AwareDatetime

    last_observed_at: AwareDatetime

    fault_state: FaultState | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def validate_observation_window(self) -> Self:
        if self.first_observed_at > self.last_observed_at:
            raise ValueError("First observation cannot follow last observation")

        return self


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: EvidenceIdentifier

    source: EvidenceSource

    observed_at: AwareDatetime

    summary: DetailedText


class Hypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: DetailedText

    confidence: ConfidenceLevel

    evidence_ids: list[EvidenceIdentifier] = Field(
        min_length=1,
        max_length=20,
    )


class InvestigationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ReportStatus

    summary: DetailedText

    hypotheses: list[Hypothesis] = Field(
        max_length=5,
    )

    recommended_actions: list[ShortText] = Field(
        max_length=10,
    )

    limitations: list[ShortText] = Field(
        max_length=10,
    )

    @model_validator(mode="after")
    def validate_report_status(self) -> Self:
        if self.status == "completed" and not self.hypotheses:
            raise ValueError("Completed investigation requires hypotheses")

        if self.status == "insufficient_evidence":
            if self.hypotheses:
                raise ValueError("Insufficient evidence cannot support hypotheses")

            if not self.limitations:
                raise ValueError("Insufficient evidence requires limitations")

        return self


def validate_report_evidence(
    report: InvestigationReport,
    evidence: Sequence[EvidenceRecord],
) -> None:
    evidence_ids = {record.evidence_id for record in evidence}

    if len(evidence_ids) != len(evidence):
        raise ValueError("Duplicate evidence identifier")

    for hypothesis in report.hypotheses:
        unknown_ids = set(hypothesis.evidence_ids) - evidence_ids

        if unknown_ids:
            raise ValueError(
                "Unknown evidence reference: " + ", ".join(sorted(unknown_ids))
            )
