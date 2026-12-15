import random

import pytest

from silentsignal.fusion.baseline import Baseline, Calibrator
from silentsignal.fusion.engine import rule_engine
from silentsignal.fusion.features import Featurizer, base_values
from silentsignal.fusion.model import RuleModel
from silentsignal.fusion.trend import Trend
from silentsignal.sim.scripted import STATES, make_frame, session


def run(frames, engine=None):
    eng = engine or rule_engine("04")
    return eng, [eng.step(f) for f in frames]


def calm_baseline():
    frames = session([("calm", 120, 0)], seed=5)
    vals = {}
    for f in frames:
        for k, v in base_values(f).items():
            if v is not None:
                vals.setdefault(k, []).append(v)
    return Baseline.from_values(vals)


# ---------- baseline ----------
def test_baseline_from_values_uses_floor():
    b = Baseline.from_values({"pspi": [0.1] * 20, "bpm": [70 + (i % 2) for i in range(20)]})
    assert b.calibrated
    assert b.stats["pspi"] == (pytest.approx(0.1), 0.03)          # zero variance -> floor
    assert b.stats["bpm"][0] == pytest.approx(70.5)
    assert b.z("bpm", 80.5) == pytest.approx(10 / 3.0)             # std floor 3 bpm


def test_baseline_json_roundtrip():
    b = calm_baseline()
    b2 = Baseline.from_json(b.to_json())
    assert b2.stats["pspi"] == pytest.approx(b.stats["pspi"])
    assert b2.calibrated


def test_calibrator_finishes_after_duration():
    c = Calibrator(duration_s=10)
    c.start(0)
    out = None
    for i in range(12):
        out = c.add({"pspi": 0.1 + 0.01 * (i % 3), "bpm": 70}, float(i)) or out
    assert out is not None and out.calibrated and not c.active


# ---------- fusion ----------
def test_calm_session_scores_calm():
    eng, res = run(session([("calm", 90, 0)], seed=1), rule_engine("04", calm_baseline()))
    tail = res[20:]
    assert max(r["score"] for r in tail) < 0.6 * eng.threshold
    assert {r["level"] for r in tail} == {"calm"}


def test_strong_pain_level_confidence_and_reasons():
    eng, res = run(session([("calm", 30, 0), ("strong", 40, 2)], seed=2), rule_engine("04", calm_baseline()))
    r = res[-1]
    assert r["level"] == "strong_pain"
    assert r["confidence"] == "high"
    tags = " | ".join(r["reasons"])
    assert "grimace" in tags and "groaning" in tags and "restless" in tags
    # pulse is ignored while movement energy > 0.5, so the HR tag appears exactly when pulse is usable
    assert ("HR" in tags) == (r["activations"]["pulse"] is not None)
    assert r["headline"].startswith("GRIMACE")


def test_hr_tag_when_still_and_heart_rate_up():
    rng = random.Random(4)
    eng = rule_engine("04", calm_baseline())
    still_pain = dict(STATES["strong"], energy=0.2, restless=False)
    for i in range(40):
        r = eng.step(make_frame("04", float(i), still_pain, rng))
    assert r["activations"]["pulse"] is not None
    assert any(t.startswith("HR ") for t in r["reasons"])


def test_missing_signals_are_not_calm():
    frames = session([("calm", 30, 0)], seed=3, face_ok=False, move_ok=False, sound_ok=False)
    _, res = run(frames)
    assert res[-1]["level"] == "no_signal"
    assert res[-1]["present"]["face"] is False


def test_renormalises_over_present_signals():
    # face + sound only (no camera movement, no pulse) can still reach the threshold
    frames = session([("calm", 20, 0), ("strong", 30, 2)], seed=4, move_ok=False, pulse_ok=False)
    eng, res = run(frames, rule_engine("04", calm_baseline()))
    assert res[-1]["score"] >= eng.threshold


# ---------- pulse rules ----------
def _pulse_only_frame(t, bpm=120, quality="good", energy=0.05):
    return {"bed": "04", "t": t, "face": {"present": False}, "sound": {"present": False},
            "movement": {"present": False} if energy is None else {"energy": energy, "restless": False,
                                                                    "hand_to_torso": False, "present": True},
            "pulse": {"bpm": bpm, "rmssd_ms": 10, "quality": quality, "present": True}}


def test_pulse_never_alerts_alone():
    eng = rule_engine("04", calm_baseline())
    res = [eng.step(_pulse_only_frame(float(i), bpm=130)) for i in range(30)]
    assert res[-1]["activations"]["pulse"] == 1.0
    assert res[-1]["score"] < eng.threshold
    assert res[-1]["level"] in ("calm", "watch")


def test_pulse_ignored_when_noisy_or_moving():
    f = Featurizer()
    f.add(_pulse_only_frame(0.0, quality="noisy"))
    assert base_values(_pulse_only_frame(0.0, quality="noisy"))["bpm"] is None
    assert base_values(_pulse_only_frame(0.0, energy=0.8))["bpm"] is None
    assert base_values(_pulse_only_frame(0.0))["bpm"] == 120


def test_pulse_raises_confidence():
    rng = random.Random(0)
    bl = calm_baseline()
    p = dict(STATES["mild"], bpm=100, rmssd=15)
    with_pulse = rule_engine("04", bl)
    without = rule_engine("04", bl)
    for i in range(30):
        a = with_pulse.step(make_frame("04", float(i), p, rng))
        b = without.step(make_frame("04", float(i), p, rng, pulse_ok=False))
    assert len(a["agreeing"]) == len(b["agreeing"]) + 1
    assert a["score"] <= b["score"] + 0.1 + 1e-9  # boost is capped


def test_rule_model_no_inputs():
    assert RuleModel().predict({}) == (0.0, {})


# ---------- trend ----------
def test_trend_rising_projects_eta():
    tr = Trend()
    out = None
    for i in range(120):  # 0.10 -> 0.34 over 2 min = 0.12/min
        out = tr.update(float(i), 0.10 + 0.002 * i, threshold=0.45)
    assert out["rising"] is True
    assert 0.5 < out["eta_min"] < 2.0


def test_trend_flat_or_noisy_is_quiet():
    rng = random.Random(1)
    tr = Trend()
    for i in range(200):
        out = tr.update(float(i), 0.15 + rng.gauss(0, 0.03), threshold=0.45)
    assert out["rising"] is False


def test_trend_too_slow_to_cross_within_horizon():
    tr = Trend()
    for i in range(60):  # 0.03/min, at 0.13 after 1 min -> ~10.7 min to reach 0.45 (> 10 min horizon)
        out = tr.update(float(i), 0.10 + 0.0005 * i, threshold=0.45)
    assert out["rising"] is False


# ---------- calibration safety ----------
def _calibrate(segments, seed=7):
    eng = rule_engine("04")  # default baseline, as on first start
    frames = session(segments, seed=seed)
    eng.start_calibration(frames[0]["t"])
    out = None
    for f in frames:
        eng.step(f)
        out = eng.pop_calibration_result() or out
    return eng, out


def test_calm_calibration_accepted():
    eng, res = _calibrate([("calm", 125, 0)])
    assert res["ok"] is True and eng.baseline.calibrated


def test_calibration_during_pain_rejected_and_old_baseline_kept():
    eng, res = _calibrate([("calm", 40, 0), ("strong", 85, 2)])
    assert res["ok"] is False and "not calm" in res["message"]
    assert eng.baseline.calibrated is False  # still the default; the pain baseline was not adopted


# ---------- a pain face alerts on its own ----------
PAIN_FACE = dict(STATES["calm"], pspi=0.50, brow=0.75, squint=0.65, nose=0.40)  # silent and still


def _hold(p, seconds=30, offset=0.0, change=None):
    from silentsignal.alerts.state_machine import AlertStateMachine

    rng, eng, sm, events = random.Random(7), rule_engine("04", calm_baseline()), AlertStateMachine("04"), []
    eng.threshold_offset = offset
    for i in range(20 + seconds):
        f = make_frame("04", 1000.0 + i, STATES["calm"] if i < 20 else p, rng)
        if change and i >= 20:
            change(f)
        r = eng.step(f)
        events += sm.step(r)
    return eng, r, events


def test_silent_pain_face_alerts_the_nurse_with_the_face_reason():
    eng, r, events = _hold(PAIN_FACE)
    assert r["agreeing"] == ["face"] and r["score"] >= eng.threshold and r["level"] == "discomfort"
    alert = next(e for e in events if e["type"] == "alert")
    assert alert["headline"] == "GRIMACE" and "brow lowered" in alert["reasons"][0]
    assert any(e["type"] == "escalate" and e["target"] == "nurse_1" for e in events)


def test_smile_squint_laugh_or_brief_frown_does_not_alert():
    def no_alert(*a, **k):
        assert not any(e["type"] == "alert" for e in _hold(*a, **k)[2])

    no_alert(dict(PAIN_FACE, brow=0.10))                                        # smile / squint: brows not lowered
    no_alert(PAIN_FACE, change=lambda f: f["sound"].update(laugh=0.6))          # laughing
    no_alert(PAIN_FACE, seconds=4)                                              # a quick frown


def test_face_rule_can_be_turned_off_and_false_alarms_make_it_stricter(monkeypatch):
    from silentsignal.config import settings
    from silentsignal.fusion.engine import face_alone_score

    feats = {"brow_down_mean5": 5.0, "laugh_mean5": 0.0}
    assert face_alone_score(feats, 0.75, 0.45) >= 0.45
    assert face_alone_score(feats, 0.75, 0.55, offset=0.10) is None
    monkeypatch.setattr(settings, "face_alert_min", 0)
    assert face_alone_score(feats, 1.0, 0.45) is None
