from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.schemas import ShortText

ApprovalDecision = Literal["approved", "rejected"]

ReviewFingerprint = Annotated[
    str,
    Field(
        strict=True,
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    ),
]


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ApprovalDecision
    reason: ShortText
    review_fingerprint: ReviewFingerprint
