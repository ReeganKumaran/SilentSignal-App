"""Escalation chain: Nurse 1 at 0 min -> Nurse 2 at 2 min -> Guardian at 4 min, stopping on ack."""
from __future__ import annotations

from dataclasses import dataclass, field

from silentsignal.config import settings


@dataclass
class Step:
    after_s: float
    target: str            # nurse_1 | nurse_2 | guardian
    fired: bool = False


def default_steps() -> list[Step]:
    return [Step(0.0, "nurse_1"), Step(settings.escalate_nurse2_s, "nurse_2"),
            Step(settings.escalate_guardian_s, "guardian")]


def contact_for(target: str) -> str:
    return {"nurse_1": settings.nurse_1_phone, "nurse_2": settings.nurse_2_phone,
            "guardian": settings.guardian_phone}.get(target, "")


@dataclass
class EscalationChain:
    start_t: float
    steps: list[Step] = field(default_factory=default_steps)
    stopped: bool = False

    def due(self, t: float) -> list[str]:
        """Targets whose time has come and that have not been contacted yet."""
        if self.stopped:
            return []
        out = []
        for s in self.steps:
            if not s.fired and t - self.start_t >= s.after_s:
                s.fired = True
                out.append(s.target)
        return out

    def stop(self) -> None:
        self.stopped = True

    @property
    def contacted(self) -> list[str]:
        return [s.target for s in self.steps if s.fired]

    @property
    def finished(self) -> bool:
        return all(s.fired for s in self.steps)
