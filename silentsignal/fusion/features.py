"""Windowed features shared by training (build_dataset) and live inference (engine).

One feature frame per second goes in; a flat dict of baseline-normalised rolling-window
features (mean, max, slope over 5 s and 15 s per signal) plus "present" masks comes out.
Using one implementation for both guarantees training and live features match.
"""
from __future__ import annotations

import collections
import math

import numpy as np

from silentsignal.fusion.baseline import Z_SIGNALS, Baseline

WINDOWS = (5, 15)
PULSE_MAX_ENERGY = 0.5  # pulse ignored while the patient is moving a lot

# base signal -> (modality, how to read it from a frame)
BASE_SIGNALS: dict[str, tuple[str, str, str]] = {
    "pspi": ("face", "face", "pspi"),
    "brow_down": ("face", "face", "brow_down"),
    "eye_squint": ("face", "face", "eye_squint"),
    "nose_upper_lip": ("face", "face", "nose_upper_lip"),
    "eye_closure": ("face", "face", "eye_closure"),
    "energy": ("movement", "movement", "energy"),
    "restless": ("movement", "movement", "restless"),
    "hand_to_torso": ("movement", "movement", "hand_to_torso"),
    "groan": ("sound", "sound", "groan"),
    "cry": ("sound", "sound", "cry"),
    "scream": ("sound", "sound", "scream"),
    "labored_breathing": ("sound", "sound", "labored_breathing"),
    "sigh": ("sound", "sound", "sigh"),
    "speech": ("sound", "sound", "speech"),
    "laugh": ("sound", "sound", "laugh"),
    "cough": ("sound", "sound", "cough"),
    "loudness_db": ("sound", "sound", "loudness_db"),
    "bpm": ("pulse", "pulse", "bpm"),
    "rmssd_ms": ("pulse", "pulse", "rmssd_ms"),
}
MODALITIES = ("face", "sound", "movement", "pulse")


def present(frame: dict, modality: str) -> bool:
    part = frame.get(modality) or {}
    if not part.get("present"):
        return False
    if modality == "pulse":
        if part.get("quality") != "good":
            return False
        energy = (frame.get("movement") or {}).get("energy")
        if energy is not None and energy > PULSE_MAX_ENERGY:
            return False
    return True


def base_values(frame: dict) -> dict[str, float | None]:
    """Read the base signals out of a feature frame; None where the modality is not present."""
    out: dict[str, float | None] = {}
    ok = {m: present(frame, m) for m in MODALITIES}
    for name, (mod, part, key) in BASE_SIGNALS.items():
        v = (frame.get(part) or {}).get(key) if ok[mod] else None
        out[name] = None if v is None else float(v)
    return out


def _slope(ts: np.ndarray, xs: np.ndarray) -> float:
    if len(xs) < 3 or ts[-1] - ts[0] < 1e-6:
        return 0.0
    tc = ts - ts.mean()
    return float((tc * (xs - xs.mean())).sum() / (tc ** 2).sum())


def feature_names() -> list[str]:
    names = []
    for w in WINDOWS:
        for s in BASE_SIGNALS:
            names += [f"{s}_mean{w}", f"{s}_max{w}", f"{s}_slope{w}"]
    names += [f"{m}_present" for m in MODALITIES]
    return names


class Featurizer:
    def __init__(self, maxlen_s: int = max(WINDOWS) + 2):
        self.hist: collections.deque[tuple[float, dict]] = collections.deque()
        self.maxlen_s = maxlen_s
        self.present_hist: collections.deque[tuple[float, dict]] = collections.deque()

    def reset(self) -> None:
        self.hist.clear()
        self.present_hist.clear()

    def add(self, frame: dict) -> dict[str, float | None]:
        t = float(frame["t"])
        base = base_values(frame)
        self.hist.append((t, base))
        self.present_hist.append((t, {m: present(frame, m) for m in MODALITIES}))
        while self.hist and t - self.hist[0][0] > self.maxlen_s:
            self.hist.popleft()
        while self.present_hist and t - self.present_hist[0][0] > max(WINDOWS):
            self.present_hist.popleft()
        return base

    def compute(self, t: float, baseline: Baseline) -> dict[str, float]:
        feats: dict[str, float] = {}
        for w in WINDOWS:
            rows = [(ti, b) for ti, b in self.hist if t - ti < w]
            for s in BASE_SIGNALS:
                pts = [(ti, b[s]) for ti, b in rows if b[s] is not None]
                if not pts:
                    feats[f"{s}_mean{w}"] = feats[f"{s}_max{w}"] = feats[f"{s}_slope{w}"] = 0.0
                    continue
                ts = np.array([p[0] for p in pts])
                xs = np.array([p[1] for p in pts], dtype=float)
                if s in Z_SIGNALS:
                    m, sd = baseline.stats[s]
                    xs = (xs - m) / sd
                feats[f"{s}_mean{w}"] = float(xs.mean())
                feats[f"{s}_max{w}"] = float(xs.max())
                feats[f"{s}_slope{w}"] = _slope(ts, xs)
        rows = [p for ti, p in self.present_hist if t - ti < WINDOWS[0]]
        for m in MODALITIES:
            feats[f"{m}_present"] = sum(1 for p in rows if p[m]) / len(rows) if rows else 0.0
        for k, v in feats.items():
            if not math.isfinite(v):
                feats[k] = 0.0
        return feats
