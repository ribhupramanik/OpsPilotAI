from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Literal
from uuid import UUID, uuid4

FaultMode = Literal[
    "normal",
    "error_rate",
    "high_latency",
    "dependency_failure",
]


@dataclass(frozen=True, slots=True)
class FaultSnapshot:
    instance_id: UUID
    generation: int
    mode: FaultMode
    changed_at: datetime


class FaultController:
    def __init__(self) -> None:
        self._instance_id = uuid4()
        self._generation = 0
        self._mode: FaultMode = "normal"
        self._changed_at = datetime.now(UTC)
        self._request_count = 0
        self._lock = Lock()

    def _snapshot_unlocked(self) -> FaultSnapshot:
        return FaultSnapshot(
            instance_id=self._instance_id,
            generation=self._generation,
            mode=self._mode,
            changed_at=self._changed_at,
        )

    def _set_mode_unlocked(
        self,
        mode: FaultMode,
    ) -> None:
        self._mode = mode
        self._generation += 1
        self._changed_at = datetime.now(UTC)
        self._request_count = 0

    def snapshot(self) -> FaultSnapshot:
        with self._lock:
            return self._snapshot_unlocked()

    def set_mode(
        self,
        mode: FaultMode,
    ) -> None:
        with self._lock:
            self._set_mode_unlocked(mode)

    def reset_if_current(
        self,
        *,
        instance_id: UUID,
        generation: int,
    ) -> FaultSnapshot | None:
        with self._lock:
            if (
                self._instance_id != instance_id
                or self._generation != generation
                or self._mode == "normal"
            ):
                return None

            self._set_mode_unlocked("normal")

            return self._snapshot_unlocked()

    def next_mode(self) -> FaultMode:
        with self._lock:
            if self._mode == "error_rate":
                self._request_count += 1

                if self._request_count % 2 == 1:
                    return "normal"

            return self._mode
