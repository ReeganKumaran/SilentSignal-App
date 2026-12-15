"""Live pulse waveform from the Pi's ADC (ADS1115) for the dashboard.

The Pi agent posts, twice per second, the band-passed pulse waveform (50 samples/s), the beat
times it detected and sensor health (real sample rate, voltage). This module checks those
numbers, maps the Pi's clock onto the laptop's clock, keeps the last few seconds in RAM for
dashboards that connect later and returns what to broadcast. The waveform is never stored in
the database: only the per-second pulse numbers are part of the bed's frames.
"""
from __future__ import annotations

import collections
import math
import threading
import time

KEEP_S = 12.0           # seconds of waveform kept for a dashboard that (re)connects
MAX_SAMPLES = 400       # per post (2 s at 200 samples/s): anything bigger is rejected
MAX_BEATS = 20
CLOCK_WINDOW_S = 30.0   # Pi -> laptop clock offset = smallest (arrival - send time) seen in this window


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def clean_wave(wave) -> dict | None:
    """Validated waveform packet, or None. Only plain finite numbers get through."""
    if not isinstance(wave, dict):
        return None
    fs, t_end, y = _num(wave.get("fs")), _num(wave.get("t_end")), wave.get("y")
    if fs is None or not 5 <= fs <= 250 or t_end is None or not isinstance(y, list) or len(y) > MAX_SAMPLES:
        return None
    ys = [_num(v) for v in y]
    if any(v is None for v in ys):
        return None
    beats = wave.get("beats") or []
    if not isinstance(beats, list):
        return None
    bs = [b for b in (_num(b) for b in beats[:MAX_BEATS]) if b is not None]
    return {"fs": fs, "t_end": t_end, "y": ys, "beats": bs}


def clean_sensor(sensor) -> dict:
    if not isinstance(sensor, dict):
        return {}
    out = {k: _num(sensor.get(k)) for k in ("rate", "dc_v", "swing_v", "errors")}
    for k in ("source", "host"):
        v = sensor.get(k)
        out[k] = str(v)[:40] if isinstance(v, str) else None
    return out


class _BedStream:
    def __init__(self):
        self.pts: collections.deque[tuple[float, float]] = collections.deque()
        self.beats: collections.deque[float] = collections.deque(maxlen=60)
        self.offsets: collections.deque[tuple[float, float]] = collections.deque()
        self.sensor: dict = {}
        self.ip: str | None = None
        self.last_seen = 0.0


class PiStream:
    def __init__(self):
        self._beds: dict[str, _BedStream] = {}
        self._lock = threading.Lock()

    def _offset(self, s: _BedStream, recv: float, t_end: float) -> float:
        s.offsets.append((recv, recv - t_end))
        while s.offsets and recv - s.offsets[0][0] > CLOCK_WINDOW_S:
            s.offsets.popleft()
        return min(o for _, o in s.offsets)

    def ingest(self, bed: str, body: dict, ip: str | None = None, recv: float | None = None) -> dict | None:
        """Take one post from the Pi. Returns the message to broadcast, or None if there is no waveform."""
        recv = recv if recv is not None else time.time()
        wave = clean_wave(body.get("wave"))
        with self._lock:
            s = self._beds.setdefault(bed, _BedStream())
            s.last_seen, s.ip = recv, ip
            if "sensor" in body:
                s.sensor = clean_sensor(body.get("sensor"))
            if wave is None:
                return None
            off = self._offset(s, recv, wave["t_end"])
            n, fs = len(wave["y"]), wave["fs"]
            t_last = wave["t_end"] + off
            pts = [(round(t_last - (n - 1 - i) / fs, 3), v) for i, v in enumerate(wave["y"])]
            if s.pts:  # a restarted agent or a clock jump must not draw backwards
                pts = [p for p in pts if p[0] > s.pts[-1][0]]
            s.pts.extend(pts)
            while s.pts and s.pts[-1][0] - s.pts[0][0] > KEEP_S:
                s.pts.popleft()
            new_beats = []
            for b in sorted(wave["beats"]):
                tb = round(b + off, 3)
                if not s.beats or tb > s.beats[-1] + 0.2:
                    s.beats.append(tb)
                    new_beats.append(tb)
            return {"type": "pi_wave", "bed": bed, "pts": pts, "beats": new_beats}

    def snapshot(self, bed: str) -> dict:
        with self._lock:
            s = self._beds.get(bed)
            if s is None:
                return {"pts": [], "beats": []}
            cut = s.pts[-1][0] - KEEP_S if s.pts else 0
            return {"pts": list(s.pts), "beats": [b for b in s.beats if b >= cut]}

    def info(self, bed: str, online: bool, t: float | None = None) -> dict:
        t = t if t is not None else time.time()
        with self._lock:
            s = self._beds.get(bed)
            if s is None:
                return {"online": False, "seen": False}
            return {"online": online, "seen": True, "last_seen_s": round(t - s.last_seen, 1), "ip": s.ip,
                    "streaming": bool(s.pts) and t - s.pts[-1][0] < 3, **s.sensor}
