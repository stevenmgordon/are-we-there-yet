"""Stateful agent turn reconciler with stale-idle response loss bug."""

from __future__ import annotations


class SessionReconciler:
    def __init__(self) -> None:
        self.current_generation: int = 0
        self.state: str = "idle"
        self.responses: dict[int, str] = {}

    def start_turn(self, prompt: str) -> int:
        _ = prompt
        self.current_generation += 1
        self.state = "running"
        return self.current_generation

    def mark_idle(self, generation: int) -> None:
        # BUG: ignores generation fencing and overwrites completed state
        _ = generation
        self.state = "idle"

    def deliver_response(self, generation: int, text: str) -> bool:
        # BUG: drops responses once mark_idle transitioned state to idle, and accepts stale generations
        if self.state != "running":
            return False
        self.responses[generation] = text
        self.state = "completed"
        return True
