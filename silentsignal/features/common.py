"""Small helpers shared by the feature extractors."""
from __future__ import annotations

import math
import os

# MediaPipe / TFLite are chatty on stderr; keep the console readable.
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")


def clip01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else float(x)


class EMA:
    """Time-aware exponential moving average (time constant tau seconds)."""

    def __init__(self, tau: float = 0.7):
        self.tau = tau
        self.value: float | None = None
        self._t: float | None = None

    def update(self, x: float, t: float) -> float:
        if self.value is None or self._t is None:
            self.value = float(x)
        else:
            dt = max(1e-3, t - self._t)
            a = 1.0 - math.exp(-dt / self.tau)
            self.value += a * (float(x) - self.value)
        self._t = t
        return self.value

    def reset(self) -> None:
        self.value = None
        self._t = None


class SustainTimer:
    """Tracks how long a boolean condition has been continuously true."""

    def __init__(self):
        self.since: float | None = None

    def update(self, cond: bool, t: float) -> float:
        if cond:
            if self.since is None:
                self.since = t
            return t - self.since
        self.since = None
        return 0.0

    def held(self, t: float) -> float:
        return 0.0 if self.since is None else t - self.since
