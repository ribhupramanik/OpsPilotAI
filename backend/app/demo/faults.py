from threading import Lock
from typing import Literal

FaultMode = Literal[
    "normal",
    "error_rate",
    "high_latency",
    "dependency_failure",
]


class FaultController:
    def __init__(self) -> None:
        self._mode: FaultMode = "normal"
        self._request_count = 0
        self._lock = Lock()

    def set_mode(self, mode: FaultMode) -> None:
        with self._lock:
            self._mode = mode
            self._request_count = 0

    def next_mode(self) -> FaultMode:
        with self._lock:
            if self._mode == "error_rate":
                self._request_count += 1

                if self._request_count % 2 == 1:
                    return "normal"

            return self._mode
