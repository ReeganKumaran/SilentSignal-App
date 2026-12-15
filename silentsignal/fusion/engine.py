"""Per-bed fusion engine: every second -> score 0..1, level, confidence, reasons, trend."""
from __future__ import annotations

from silentsignal.features.common import SustainTimer
from silentsignal.fusion import reasons as reasons_mod
from silentsignal.fusion.baseline import Baseline, Calibrator
from silentsignal.fusion.features import MODALITIES, Featurizer
from silentsignal.fusion.model import RuleModel, load_model, modality_activations
from silentsignal.fusion.trend import Trend

WATCH_FRACTION = 0.6       # watch level starts at 60% of the alert threshold
AGREE_MIN = 0.3            # a modality "agrees" when its activation is at least this
STRONG_FACE, STRONG_SOUND = 0.5, 0.5  # strong_pain = high PSPI + groan together
CAL_MAX_UNCALM = 0.2       # reject a calibration if >20% of its frames scored at alert level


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
        if all(acts[m] is None for m in ("face", "sound", "movement")):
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
            "present": {m: acts[m] is not None for m in MODALITIES},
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
