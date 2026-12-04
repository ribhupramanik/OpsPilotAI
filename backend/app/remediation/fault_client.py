from typing import Annotated
from uuid import UUID

import httpx
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
)

from app.demo.faults import FaultMode


class FaultState(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        revalidate_instances="always",
    )

    instance_id: UUID
    generation: Annotated[int, Field(strict=True, ge=0)]
    mode: FaultMode
    changed_at: AwareDatetime


class FaultStateError(RuntimeError):
    def __init__(
        self,
        code: str,
    ) -> None:
        self.code = code
        super().__init__(code)


class FaultControlClient:
    def __init__(
        self,
        *,
        demo_http: httpx.Client,
        fault_token: str,
    ) -> None:
        if (
            not isinstance(fault_token, str)
            or not fault_token.strip()
            or fault_token != fault_token.strip()
            or not fault_token.isascii()
            or not fault_token.isprintable()
        ):
            raise ValueError("Invalid fault control token")

        self._demo_http = demo_http
        self._fault_token = fault_token

    def get_state(self) -> FaultState:
        try:
            response = self._demo_http.get(
                "/internal/faults/state",
                headers={
                    "X-Demo-Fault-Token": self._fault_token,
                    "Cache-Control": "no-cache",
                },
                follow_redirects=False,
            )

        except httpx.RequestError:
            raise FaultStateError("fault_state_request_failed") from None

        if response.status_code != 200:
            raise FaultStateError("fault_state_http_error")

        try:
            return FaultState.model_validate_json(
                response.content,
                strict=True,
            )

        except (ValueError, RecursionError):
            raise FaultStateError("invalid_fault_state") from None

    def reset_demo_fault(
        self,
        *,
        expected_state: FaultState,
    ) -> dict:
        expected_state = FaultState.model_validate(expected_state)

        details = {
            "service_name": "demo-api",
            "before": expected_state.model_dump(
                mode="json",
            ),
        }

        result = {
            "action": "reset_demo_fault",
            "status": "indeterminate",
            "error_code": "reset_outcome_unknown",
            "details": details,
        }

        if expected_state.mode == "normal":
            result["status"] = "blocked"
            result["error_code"] = "fault_already_normal"

            return result

        try:
            response = self._demo_http.post(
                "/internal/faults/reset",
                headers={
                    "X-Demo-Fault-Token": self._fault_token,
                },
                json={
                    "instance_id": str(expected_state.instance_id),
                    "generation": expected_state.generation,
                },
                follow_redirects=False,
            )

        except httpx.RequestError:
            return result

        if response.status_code != 200:
            details["http_status"] = response.status_code

            if response.status_code == 409:
                result["status"] = "blocked"
                result["error_code"] = "fault_state_changed"

            elif response.status_code in (403, 404, 422):
                result["status"] = "failed"
                result["error_code"] = "reset_rejected"

            return result

        result["error_code"] = "invalid_reset_acknowledgement"

        try:
            recovered_state = FaultState.model_validate_json(
                response.content,
                strict=True,
            )

        except (ValueError, RecursionError):
            return result

        if (
            recovered_state.instance_id != expected_state.instance_id
            or recovered_state.generation != expected_state.generation + 1
            or recovered_state.mode != "normal"
            or recovered_state.changed_at < expected_state.changed_at
        ):
            return result

        details["after"] = recovered_state.model_dump(
            mode="json",
        )

        result["status"] = "succeeded"
        result.pop("error_code")

        return result
