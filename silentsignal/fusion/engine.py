"""Per-bed fusion engine: every second -> score 0..1, level, confidence, reasons, trend."""
from __future__ import annotations

from silentsignal.config import settings
from silentsignal.features.common import SustainTimer, clip01
from silentsignal.fusion import reasons as reasons_mod
from silentsignal.fusion.baseline import Baseline, Calibrator
from silentsignal.fusion.features import MODALITIES, Featurizer, present
from silentsignal.fusion.model import RuleModel, act, load_model, modality_activations
from silentsignal.fusion.trend import Trend

WATCH_FRACTION = 0.6       # watch level starts at 60% of the alert threshold
AGREE_MIN = 0.3            # a modality "agrees" when its activation is at least this
STRONG_FACE, STRONG_SOUND = 0.5, 0.5  # strong_pain = high PSPI + groan together
CAL_MAX_UNCALM = 0.2       # reject a calibration if >20% of its frames scored at alert level
FACE_ALONE_BROW_MIN = 0.5  # brows must be clearly lowered: smiling and squinting raise the cheeks, not this
FACE_ALONE_LAUGH_MAX = 0.2


def face_alone_score(feats: dict, face: float | None, threshold: float, offset: float = 0.0) -> float | None:
    """Score for a clear pain face without any other sign (many patients cannot make a sound), or None.

    The fusion weights alone can never reach the threshold with one signal. Nurses' false-alarm feedback
    (offset) makes this rule stricter as well."""
    if settings.face_alert_min <= 0 or face is None:
        return None
    need = min(0.95, settings.face_alert_min + offset)
    if face < need or act(feats["brow_down_mean5"]) < FACE_ALONE_BROW_MIN or feats["laugh_mean5"] > FACE_ALONE_LAUGH_MAX:
        return None
    return clip01(threshold + 0.15 * (face - need) / (1 - need))


def confidence_label(n_agree: int) -> str:
    return "high" if n_agree >= 3 else "medium" if n_agree == 2 else "low"


class BedEngine:
    def __init__(self, bed: str, model=None, baseline: Baseline | None = None):
        self.bed = bed
        self.model = model or load_model()
        self.baseline = baseline or Baseline.default()
        self.featurizer = Featurizer()
        self.calibrator = Calibrator()
        self.trend = Trend()
        self.timers = {m: SustainTimer() for m in MODALITIES}
        self.last: dict | None = None
        self._cal_n = self._cal_high = 0
        self._cal_result: dict | None = None
        self.threshold_offset = 0.0   # per-bed nudge from nurses' false-alarm feedback

    @property
    def threshold(self) -> float:
        return self.model.threshold + self.threshold_offset

    def start_calibration(self, t: float) -> None:
        self.calibrator.start(t)
        self._cal_n = self._cal_high = 0

    def pop_calibration_result(self) -> dict | None:
        """{"ok": True, "frames": n} or {"ok": False, "message": ...} once, when a calibration ends."""
        r, self._cal_result = self._cal_result, None
        return r

    def set_baseline(self, b: Baseline) -> None:
        self.baseline = b
        self.trend.reset()

    def step(self, frame: dict) -> dict:
        t = float(frame["t"])
        base = self.featurizer.add(frame)
        calibrating = self.calibrator.active
        new_bl = self.calibrator.add(base, t) if calibrating else None

        feats = self.featurizer.compute(t, self.baseline)
        score, contrib = self.model.predict(feats)
        acts = modality_activations(feats)
        thr = self.threshold
        face_alone = face_alone_score(feats, acts["face"], thr, self.threshold_offset)
        if face_alone is not None:
            score = max(score, face_alone)

        if calibrating:  # judge calmness against the baseline in use before this calibration
            self._cal_n += 1
            self._cal_high += int(score >= thr)
        if new_bl is not None:
            uncalm = self._cal_high / max(1, self._cal_n)
            if not new_bl.calibrated:
                self._cal_result = {"ok": False, "message": "calibration rejected: patient not visible or audible "
                                                            "for enough of the 2 minutes"}
            elif uncalm > CAL_MAX_UNCALM:
                self._cal_result = {"ok": False, "uncalm_fraction": round(uncalm, 2),
                                    "message": f"calibration rejected: patient was not calm for {uncalm:.0%} of the "
                                               "2 minutes; previous baseline kept"}
            else:
                self.set_baseline(new_bl)
                self._cal_result = {"ok": True, "frames": new_bl.n_frames, "uncalm_fraction": round(uncalm, 2)}

        agree = [m for m in MODALITIES if (acts[m] or 0.0) >= AGREE_MIN]
        for m in MODALITIES:
            self.timers[m].update(m in agree, t)
        durations = {m: self.timers[m].held(t) for m in MODALITIES}

        strong = score >= thr and (acts["face"] or 0) >= STRONG_FACE and (acts["sound"] or 0) >= STRONG_SOUND
        present_now = {m: present(frame, m) for m in MODALITIES}
        if not any(present_now[m] for m in ("face", "sound", "movement")):
            level = "no_signal"  # never report "calm" when we cannot see or hear the patient
        elif strong:
            level = "strong_pain"
        elif score >= thr:
            level = "discomfort"
        elif score >= WATCH_FRACTION * thr:
            level = "watch"
        else:
            level = "calm"

        tags, heads = reasons_mod.build(frame, acts, contrib, durations, self.baseline)
        if level == "no_signal":
            self.trend.reset()
            trend = {"rising": False, "eta_min": None, "slope_per_min": 0.0}
        else:
            trend = self.trend.update(t, score, thr)

        result = {
            "bed": self.bed,
            "t": t,
            "score": round(score, 3),
            "threshold": round(thr, 3),
            "level": level,
            "confidence": confidence_label(len(agree)),
            "agreeing": agree,
            "activations": {m: (None if v is None else round(v, 3)) for m, v in acts.items()},
            "present": present_now,
            "durations": {m: round(v, 1) for m, v in durations.items()},
            "reasons": tags,
            "headline": reasons_mod.headline(heads),
            "trend": trend,
            "baseline": {"calibrated": self.baseline.calibrated,
                         "calibrating": self.calibrator.active,
                         "progress": round(self.calibrator.progress(t), 2)},
            "model": getattr(self.model, "kind", "rule"),
            "frame": frame,
        }
        self.last = result
        return result


def rule_engine(bed: str, baseline: Baseline | None = None) -> BedEngine:
    """Engine with the hand-weighted rule (used by tests and the simulated ward)."""
    return BedEngine(bed, model=RuleModel(), baseline=baseline)
