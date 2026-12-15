"""Synthetic feature frames for demo mode and tests.

SYNTHETIC DATA: used only to drive SIMULATE mode and unit/integration tests. It is never used
to train the shipped model or to produce docs/METRICS.md.
"""
from __future__ import annotations

import math
import random

# per-state means; noise is added on top
STATES: dict[str, dict] = {
    "calm":     {"pspi": 0.10, "brow": 0.10, "squint": 0.15, "nose": 0.05, "energy": 0.08, "groan": 0.01, "cry": 0.0,
                 "scream": 0.0, "speech": 0.02, "db": -50, "bpm": 74, "rmssd": 42, "breath": 0.0, "restless": False, "hand": False},
    "talking":  {"pspi": 0.13, "brow": 0.12, "squint": 0.18, "nose": 0.08, "energy": 0.18, "groan": 0.02, "cry": 0.0,
                 "scream": 0.0, "speech": 0.7, "db": -32, "bpm": 78, "rmssd": 38, "breath": 0.0, "restless": False, "hand": False},
    "mild":     {"pspi": 0.24, "brow": 0.38, "squint": 0.35, "nose": 0.15, "energy": 0.22, "groan": 0.12, "cry": 0.0,
                 "scream": 0.0, "speech": 0.05, "db": -40, "bpm": 84, "rmssd": 32, "breath": 0.08, "restless": False, "hand": False},
    "strong":   {"pspi": 0.50, "brow": 0.75, "squint": 0.65, "nose": 0.40, "energy": 0.50, "groan": 0.55, "cry": 0.05,
                 "scream": 0.0, "speech": 0.03, "db": -28, "bpm": 98, "rmssd": 20, "breath": 0.35, "restless": True, "hand": True},
}


def _mix(a: dict, b: dict, w: float) -> dict:
    out = {}
    for k in a:
        if isinstance(a[k], bool):
            out[k] = b[k] if w >= 0.5 else a[k]
        else:
            out[k] = a[k] + (b[k] - a[k]) * w
    return out


def make_frame(bed: str, t: float, p: dict, rng: random.Random, *, face_ok=True, move_ok=True,
               sound_ok=True, pulse_ok=True, noise: float = 1.0) -> dict:
    def n(sd):
        return rng.gauss(0, sd * noise)

    def c(x):
        return round(min(1.0, max(0.0, x)), 3)

    brow, squint, nose = c(p["brow"] + n(0.02)), c(p["squint"] + n(0.02)), c(p["nose"] + n(0.015))
    pspi = c((5 * brow + 5 * squint + 5 * nose) / 16 + n(0.01)) if p["pspi"] > 0.2 else c(p["pspi"] + n(0.015))
    return {
        "bed": bed, "t": round(t, 3),
        "face": ({"pspi": pspi, "brow_down": brow, "eye_squint": squint, "nose_upper_lip": nose,
                  "eye_closure": 0.0, "present": True} if face_ok else {"present": False}),
        "movement": ({"energy": c(p["energy"] + n(0.025)), "restless": p["restless"], "hand_to_torso": p["hand"],
                      "source": "pose", "present": True} if move_ok else {"present": False}),
        "sound": ({"groan": c(p["groan"] + abs(n(0.02))), "cry": c(p["cry"] + abs(n(0.005))),
                   "scream": c(p["scream"] + abs(n(0.003))), "speech": c(p["speech"] + abs(n(0.02))),
                   "laugh": c(abs(n(0.01))), "cough": c(abs(n(0.01))),
                   "labored_breathing": c(p.get("breath", 0.0) + abs(n(0.01))), "sigh": c(abs(n(0.01))),
                   "loudness_db": round(p["db"] + n(1.5), 1), "present": True} if sound_ok else {"present": False}),
        "pulse": ({"bpm": round(p["bpm"] + n(1.2), 1), "rmssd_ms": round(max(5, p["rmssd"] + n(2.5)), 1),
                   "quality": "good", "present": True} if pulse_ok else {"present": False, "offline": True}),
    }


def session(segments: list[tuple[str, float, int | str]], bed="04", t0=1_700_000_000.0, seed=0,
            person="synthetic", **kw) -> list[dict]:
    """segments: [(state, seconds, label)], with smooth 8 s transitions between states."""
    rng = random.Random(seed)
    frames, t, prev = [], t0, None
    for state, secs, label in segments:
        for i in range(int(secs)):
            w = min(1.0, i / 8.0) if prev and prev != state else 1.0
            p = _mix(STATES[prev], STATES[state], w) if prev and w < 1 else STATES[state]
            fr = make_frame(bed, t, p, rng, **kw)
            fr["label"], fr["person"] = label, person
            frames.append(fr)
            t += 1.0
        prev = state
    return frames


class ScriptedPatient:
    """Reactive demo patient: calm -> rising -> strong pain; eases only after the alert is acknowledged.

    Timeline (seconds from start, compressed for a 3-minute live demo):
      0..calm_s            calm
      calm_s..+rise_s      slow rise towards mild discomfort (trend early warning)
      then                 strong pain (grimace + groaning + restless + HR up) until acknowledged
      after ack            eases back to calm over ease_s (recovery: "did the care work?")
    """

    def __init__(self, bed: str = "04", calm_s: float = 40, rise_s: float = 60, ease_s: float = 45, seed: int = 1,
                 loop: bool = True):
        self.bed, self.calm_s, self.rise_s, self.ease_s, self.loop = bed, calm_s, rise_s, ease_s, loop
        self.rng = random.Random(seed)
        self.start_t: float | None = None
        self.ack_t: float | None = None
        self.calm_again_t: float | None = None

    def reset(self, t: float) -> None:
        self.start_t, self.ack_t, self.calm_again_t = t, None, None

    def acknowledge(self, t: float) -> None:
        if self.ack_t is None and self.phase(t) in ("strong", "rising"):
            self.ack_t = t

    def phase(self, t: float) -> str:
        if self.start_t is None:
            self.reset(t)
        e = t - self.start_t
        if self.ack_t is not None:
            return "easing" if t - self.ack_t < self.ease_s else "recovered"
        if e < self.calm_s:
            return "calm"
        if e < self.calm_s + self.rise_s:
            return "rising"
        return "strong"

    def params(self, t: float) -> dict:
        ph = self.phase(t)
        e = t - self.start_t
        if ph == "calm":
            return STATES["calm"]
        if ph == "rising":
            w = (e - self.calm_s) / self.rise_s  # 0..1 calm -> mild (stays below the alert threshold)
            return _mix(STATES["calm"], STATES["mild"], 0.85 * w)
        if ph == "strong":
            w = min(1.0, (e - self.calm_s - self.rise_s) / 6.0)
            return _mix(STATES["mild"], STATES["strong"], w)
        if ph == "easing":
            w = (t - self.ack_t) / self.ease_s
            return _mix(STATES["strong"], STATES["calm"], 0.5 - 0.5 * math.cos(math.pi * min(1.0, w)))
        # recovered: stay calm; optionally loop the demo after a while
        if self.calm_again_t is None:
            self.calm_again_t = t
        if self.loop and t - self.calm_again_t > 120:
            self.reset(t)
        return STATES["calm"]

    def frame(self, t: float) -> dict:
        return make_frame(self.bed, t, self.params(t), self.rng)
