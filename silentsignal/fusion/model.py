"""Fusion models with one interface: predict(features) -> (score 0..1, contributions by modality).

* RuleModel: hand-weighted fallback (face 0.4, sound 0.3, movement 0.2, pulse 0.1), renormalised
  over whichever signals are present. Used when there is no trained model.
* TrainedModel: scikit-learn pipeline saved by training/train.py (logistic regression by default:
  contributions = coefficient x scaled value).

Pulse rule (both models): pulse can raise confidence but never triggers an alert on its own.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from silentsignal.config import settings
from silentsignal.features.common import clip01
from silentsignal.fusion.features import BASE_SIGNALS, MODALITIES

log = logging.getLogger(__name__)

RULE_WEIGHTS = {"face": 0.4, "sound": 0.3, "movement": 0.2, "pulse": 0.1}
RULE_THRESHOLD = 0.45
PULSE_MAX_BOOST = 0.10
PRESENT_MIN = 0.5            # modality present for at least half of the last 5 s
MODEL_PATH = settings.models_dir / "model.joblib"


def act(z: float, lo: float = 1.5, span: float = 3.0) -> float:
    """Map a baseline z-score to a 0..1 activation (z<=1.5 -> 0, z>=4.5 -> 1)."""
    return clip01((z - lo) / span)


def modality_present(feats: dict) -> dict[str, bool]:
    return {m: feats.get(f"{m}_present", 0.0) >= PRESENT_MIN for m in MODALITIES}


def modality_activations(feats: dict) -> dict[str, float | None]:
    """Interpretable 0..1 evidence per modality (None = signal not present)."""
    pres = modality_present(feats)
    out: dict[str, float | None] = {m: None for m in MODALITIES}
    if pres["face"]:
        out["face"] = act(feats["pspi_mean5"])
    if pres["sound"]:
        distress = max(feats["groan_mean5"], feats["cry_mean5"], feats["scream_mean5"])
        out["sound"] = clip01((distress - 0.05) / 0.35)
    if pres["movement"]:
        out["movement"] = max(act(feats["energy_mean15"]), 0.7 * feats["restless_max5"],
                              0.6 * feats["hand_to_torso_max5"])
    if pres["pulse"]:
        out["pulse"] = max(act(feats["bpm_mean15"]), act(-feats["rmssd_ms_mean15"]))
    return out


def _cap_pulse(score: float, score_without_pulse: float) -> float:
    return min(score, score_without_pulse + PULSE_MAX_BOOST)


class RuleModel:
    kind = "rule"

    def __init__(self, threshold: float = RULE_THRESHOLD):
        self.threshold = threshold
        self.meta: dict = {"kind": "rule"}

    def predict(self, feats: dict) -> tuple[float, dict[str, float]]:
        a = modality_activations(feats)
        present = [m for m in MODALITIES if a[m] is not None]
        if not present:
            return 0.0, {}
        wsum = sum(RULE_WEIGHTS[m] for m in present)
        contrib = {m: RULE_WEIGHTS[m] * a[m] / wsum for m in present}
        score = sum(contrib.values())
        np_present = [m for m in present if m != "pulse"]
        if np_present:
            w2 = sum(RULE_WEIGHTS[m] for m in np_present)
            score_np = sum(RULE_WEIGHTS[m] * a[m] for m in np_present) / w2
        else:
            score_np = 0.0
        return clip01(_cap_pulse(score, score_np)), contrib


def _feature_modality(name: str) -> str:
    for m in MODALITIES:
        if name == f"{m}_present":
            return m
    base = name.rsplit("_", 1)[0]
    return BASE_SIGNALS[base][0] if base in BASE_SIGNALS else "other"


class TrainedModel:
    def __init__(self, artifact: dict):
        self.pipeline = artifact["pipeline"]
        self.features: list[str] = artifact["features"]
        self.threshold: float = float(artifact["threshold"])
        self.kind: str = artifact.get("kind", "logreg")
        self.meta: dict = artifact.get("meta", {})
        self._mods = [_feature_modality(f) for f in self.features]

    def predict(self, feats: dict) -> tuple[float, dict[str, float]]:
        x = np.array([[feats.get(f, 0.0) for f in self.features]], dtype=float)
        score = float(self.pipeline.predict_proba(x)[0, 1])
        contrib: dict[str, float] = {}
        clf = self.pipeline[-1]
        if hasattr(clf, "coef_"):
            xs = self.pipeline[:-1].transform(x)[0]
            for m, c in zip(self._mods, clf.coef_[0] * xs):
                contrib[m] = contrib.get(m, 0.0) + float(c)
        else:  # tree model: fall back to interpretable activations for the reasons
            contrib = {m: v for m, v in modality_activations(feats).items() if v is not None}
        # pulse never triggers alone: with no face/sound/movement evidence, stay below threshold
        a = modality_activations(feats)
        if max((a[m] or 0.0) for m in ("face", "sound", "movement")) < 0.15:
            score = min(score, 0.9 * self.threshold)
        return clip01(score), contrib


def load_model(path: Path = MODEL_PATH):
    if path.exists():
        try:
            import joblib

            m = TrainedModel(joblib.load(path))
            log.info("loaded trained %s model (threshold %.2f) from %s", m.kind, m.threshold, path)
            return m
        except Exception:
            log.exception("could not load %s; using the rule model", path)
    thr = RULE_THRESHOLD
    rule_json = path.parent / "rule.json"
    if rule_json.exists():  # threshold tuned on recorded data by training/train.py
        try:
            import json

            thr = float(json.loads(rule_json.read_text())["threshold"])
        except Exception:
            log.exception("could not read %s", rule_json)
    log.info("no trained model: using the hand-weighted rule (threshold %.2f)", thr)
    return RuleModel(threshold=thr)
