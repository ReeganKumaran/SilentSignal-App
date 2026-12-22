"""Laptop side of the pulse link: holds the latest pulse frame posted by the Pi agent.

The Pi POSTs /api/pulse once per second. If nothing arrives for PI_TIMEOUT_S, pulse is
reported as offline (present=false) and fusion drops it.
"""
from __future__ import annotations

import math
import threading
import time

from silentsignal.config import settings

LIMITS = {"bpm": (20.0, 250.0), "rmssd_ms": (0.0, 1000.0), "amplitude_v": (0.0, 10.0)}


def clean_pulse(frame: dict) -> dict:
    """Only plain finite numbers in a possible range get through; anything else becomes None.

    These values go straight into fusion: one bad reading must never stop the ward loop, and a NaN
    would make the dashboard's messages unreadable for the browser."""
    out: dict = {}
    for k, (lo, hi) in LIMITS.items():
        if k in frame:
            v = frame[k]
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi
            out[k] = v if ok else None
    if isinstance(frame.get("quality"), str):
        out["quality"] = frame["quality"][:20]
    if "present" in frame:
        out["present"] = bool(frame["present"])
    return out


class PulseClient:
    def __init__(self, timeout_s: float | None = None):
        self.timeout_s = timeout_s if timeout_s is not None else settings.pi_timeout_s
        self._frames: dict[str, tuple[dict, float]] = {}
        self._lock = threading.Lock()

    def update(self, bed: str, frame: dict, t: float | None = None) -> None:
        with self._lock:
            self._frames[bed] = (clean_pulse(frame), t if t is not None else time.time())

    def online(self, bed: str, t: float | None = None) -> bool:
        t = t if t is not None else time.time()
        with self._lock:
            item = self._frames.get(bed)
        return item is not None and t - item[1] <= self.timeout_s

    def snapshot(self, bed: str, t: float | None = None) -> dict:
        t = t if t is not None else time.time()
        with self._lock:
            item = self._frames.get(bed)
        if item is None or t - item[1] > self.timeout_s:
            return {"present": False, "offline": True}
        f = dict(item[0])
        f.setdefault("present", f.get("quality") != "no_contact")
        f["offline"] = False
        return f
