"""Laptop side of the pulse link: holds the latest pulse frame posted by the Pi agent.

The Pi POSTs /api/pulse once per second. If nothing arrives for PI_TIMEOUT_S, pulse is
reported as offline (present=false) and fusion drops it.
"""
from __future__ import annotations

import threading
import time

from silentsignal.config import settings


class PulseClient:
    def __init__(self, timeout_s: float | None = None):
        self.timeout_s = timeout_s if timeout_s is not None else settings.pi_timeout_s
        self._frames: dict[str, tuple[dict, float]] = {}
        self._lock = threading.Lock()

    def update(self, bed: str, frame: dict, t: float | None = None) -> None:
        with self._lock:
            self._frames[bed] = (dict(frame), t if t is not None else time.time())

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
