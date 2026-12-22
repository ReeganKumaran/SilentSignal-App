"""Auto-estimated PAINAD / FLACC / CPOT from engine results (synthetic sessions)."""
from silentsignal.alerts import state_machine as sm
from silentsignal.fusion import scales
from silentsignal.fusion.engine import rule_engine
from silentsignal.sim.scripted import session
from tests.test_fusion import calm_baseline


def last_result(segments, seed=21, **kw):
    eng = rule_engine("04", calm_baseline())
    r = None
    for f in session(segments, seed=seed, **kw):
        r = eng.step(f)
    return r


def items(a):
    return {i["item"]: i for i in a["items"]}


def test_calm_scores_zero_on_every_scale():
    r = last_result([("calm", 60, 0)])
    for name in scales.SCALES:
        a = scales.assess(name, r, sm.NORMAL, None)
        assert a["total"] == 0, (name, a["text"])
    assert items(scales.assess("painad", r, sm.NORMAL, None))["Consolability"]["score"] == 0


def test_strong_pain_is_severe_painad_and_flacc_and_cpot_pain_likely():
    r = last_result([("calm", 30, 0), ("strong", 50, 2)])
    p = scales.assess("painad", r, sm.ALERT, None)
    assert p["total"] >= 6 and p["band"] == "severe"
    it = items(p)
    assert it["Facial expression"]["score"] == 2 and "grimacing" in it["Facial expression"]["why"]
    assert it["Breathing"]["score"] >= 1 and it["Negative vocalisation"]["score"] == 2
    assert it["Consolability"]["score"] is None          # only judged after care
    assert scales.assess("flacc", r, sm.ALERT, None)["band"] == "severe"
    assert scales.assess("cpot", r, sm.ALERT, None)["band"] == "pain likely"


def test_cpot_never_guesses_muscle_tension():
    r = last_result([("calm", 30, 0), ("strong", 40, 2)])
    c = scales.assess("cpot", r, sm.ALERT, None)
    assert items(c)["Muscle tension"]["score"] is None
    assert c["max_assessed"] == 6 and "not assessed" in c["text"]


def test_missing_signals_are_not_scored_as_calm():
    r = last_result([("calm", 30, 0)], face_ok=False, sound_ok=False)
    p = scales.assess("painad", r, sm.NORMAL, None)
    it = items(p)
    assert it["Facial expression"]["score"] is None and it["Breathing"]["score"] is None
    assert p["assessed"] < p["of"]


def test_no_signals_at_all_is_not_assessed_instead_of_no_pain():
    r = last_result([("strong", 30, 2)], face_ok=False, sound_ok=False, move_ok=False)
    assert r["level"] == "no_signal"
    for name in scales.SCALES:
        for state in (sm.NORMAL, sm.RECOVERY):  # after care, silence is not "settling" either
            a = scales.assess(name, r, state, r["t"] - 60)
            assert a["total"] is None and a["band"] == "not assessed" and a["assessed"] == 0, a
            assert "not assessed" in a["text"] and "0/" not in a["text"]


def test_consolability_after_care():
    pain = last_result([("calm", 30, 0), ("strong", 40, 2)])
    calm = last_result([("calm", 60, 0)])
    t = pain["t"]
    assert items(scales.assess("painad", calm, sm.RECOVERY, t - 60))["Consolability"]["score"] == 1
    still = items(scales.assess("painad", pain, sm.RECOVERY, t - 400))["Consolability"]
    assert still["score"] == 2 and "still distressed" in still["why"]


def test_alert_event_and_nurse_template_carry_the_scale():
    from silentsignal.integrations import gemini

    eng, m = rule_engine("04", calm_baseline()), sm.AlertStateMachine("04")
    alert = None
    for f in session([("calm", 30, 0), ("strong", 40, 2)], seed=3):
        r = eng.step(f)
        r["scale"] = scales.assess("painad", r, m.state, m.ack_t)
        for ev in m.step(r):
            if ev["type"] == "alert":
                alert = ev
    assert alert and alert["scale"].startswith("PAINAD")
    assert "PAINAD" in gemini.template_nurse(alert)
    assert "scale" in gemini.event_payload(alert)
