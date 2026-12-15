"""Pain-trend early warning: slope of the score over the last 5 minutes.

If the score is rising and the straight-line projection crosses the alert threshold within
10 minutes, emit an EARLY WARNING ("rising, likely to cross the threshold in ~N min").
This is an early warning, not a prediction of certainty.
"""
from __future__ import annotations

import collections

import numpy as np

WINDOW_S = 300
HORIZON_S = 600
MIN_POINTS = 45
MIN_SLOPE_PER_MIN = 0.02
MIN_R2 = 0.3


class Trend:
    def __init__(self, window_s: float = WINDOW_S, horizon_s: float = HORIZON_S):
        self.window_s, self.horizon_s = window_s, horizon_s
        self.hist: collections.deque[tuple[float, float]] = collections.deque()

    def reset(self) -> None:
        self.hist.clear()

    def update(self, t: float, score: float, threshold: float) -> dict:
        self.hist.append((t, score))
        while self.hist and t - self.hist[0][0] > self.window_s:
            self.hist.popleft()
        out = {"rising": False, "eta_min": None, "slope_per_min": 0.0}
        if len(self.hist) < MIN_POINTS:
            return out
        ts = np.array([h[0] for h in self.hist]) - t
        ys = np.array([h[1] for h in self.hist])
        tc = ts - ts.mean()
        denom = float((tc ** 2).sum())
        if denom <= 0:
            return out
        slope = float((tc * (ys - ys.mean())).sum() / denom)  # per second
        intercept = float(ys.mean() - slope * ts.mean())       # fitted value now (ts = 0)
        resid = ys - (intercept + slope * ts)
        ss_tot = float(((ys - ys.mean()) ** 2).sum())
        r2 = 1 - float((resid ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
        out["slope_per_min"] = round(slope * 60, 4)
        if slope * 60 < MIN_SLOPE_PER_MIN or r2 < MIN_R2 or score >= threshold:
            return out
        fitted_now = max(intercept, score)
        eta_s = (threshold - fitted_now) / slope
        if 0 < eta_s <= self.horizon_s:
            out["rising"] = True
            out["eta_min"] = round(eta_s / 60, 1)
        return out
