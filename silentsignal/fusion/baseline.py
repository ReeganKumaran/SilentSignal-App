"""Personal baseline: mean/std per signal from ~2 min of calm, used to z-score live features."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

# Signals that are z-scored against the personal baseline. (floor = minimum std, so a very
# still calibration does not turn tiny fluctuations into huge z-scores)
Z_SIGNALS: dict[str, dict] = {
    "pspi":           {"mean": 0.10, "std": 0.05, "floor": 0.03},
    "brow_down":      {"mean": 0.10, "std": 0.08, "floor": 0.04},
    "eye_squint":     {"mean": 0.15, "std": 0.08, "floor": 0.04},
    "nose_upper_lip": {"mean": 0.05, "std": 0.05, "floor": 0.03},
    "eye_closure":    {"mean": 0.00, "std": 0.05, "floor": 0.05},
    "energy":         {"mean": 0.10, "std": 0.06, "floor": 0.04},
    "loudness_db":    {"mean": -50.0, "std": 6.0, "floor": 3.0},
    "bpm":            {"mean": 75.0, "std": 6.0, "floor": 3.0},
    "rmssd_ms":       {"mean": 40.0, "std": 12.0, "floor": 5.0},
}

CALIBRATION_S = 120


@dataclass
class Baseline:
    stats: dict[str, tuple[float, float]] = field(default_factory=dict)  # signal -> (mean, std)
    calibrated: bool = False
    n_frames: int = 0
    t: float | None = None

    @classmethod
    def default(cls) -> "Baseline":
        return cls({k: (v["mean"], v["std"]) for k, v in Z_SIGNALS.items()}, calibrated=False)

    @classmethod
    def from_values(cls, values: dict[str, list[float]], t: float | None = None) -> "Baseline":
        """values: signal -> list of observed values (None/NaN already removed)."""
        b = cls.default()
        n = 0
        for k, spec in Z_SIGNALS.items():
            xs = [float(x) for x in values.get(k, []) if x is not None and not math.isnan(float(x))]
            n = max(n, len(xs))
            if len(xs) >= 10:
                m = sum(xs) / len(xs)
                sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
                b.stats[k] = (m, max(sd, spec["floor"]))
        b.calibrated = n >= 10
        b.n_frames = n
        b.t = t
        return b

    def z(self, signal: str, value: float | None) -> float | None:
        if value is None:
            return None
        m, sd = self.stats.get(signal, (0.0, 1.0))
        return (float(value) - m) / sd

    def mean(self, signal: str) -> float | None:
        s = self.stats.get(signal)
        return s[0] if s else None

    def to_json(self) -> str:
        return json.dumps({"stats": self.stats, "calibrated": self.calibrated, "n_frames": self.n_frames, "t": self.t})

    @classmethod
    def from_json(cls, s: str) -> "Baseline":
        d = json.loads(s)
        return cls({k: tuple(v) for k, v in d["stats"].items()}, d["calibrated"], d.get("n_frames", 0), d.get("t"))


class Calibrator:
    """Collects base-signal values for CALIBRATION_S seconds, then produces a Baseline."""

    def __init__(self, duration_s: float = CALIBRATION_S):
        self.duration_s = duration_s
        self.start_t: float | None = None
        self.values: dict[str, list[float]] = {k: [] for k in Z_SIGNALS}

    def start(self, t: float) -> None:
        self.start_t = t
        self.values = {k: [] for k in Z_SIGNALS}

    @property
    def active(self) -> bool:
        return self.start_t is not None

    def progress(self, t: float) -> float:
        if self.start_t is None:
            return 0.0
        return min(1.0, (t - self.start_t) / self.duration_s)

    def add(self, base: dict[str, float | None], t: float) -> Baseline | None:
        if self.start_t is None:
            return None
        for k in Z_SIGNALS:
            v = base.get(k)
            if v is not None:
                self.values[k].append(v)
        if t - self.start_t >= self.duration_s:
            self.start_t = None
            return Baseline.from_values(self.values, t)
        return None
