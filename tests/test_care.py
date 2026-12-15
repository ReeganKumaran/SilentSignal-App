"""'What care works' notes, false-alarm tuning, and nurse-feedback training data."""
import json
import time

from silentsignal.alerts import care
from silentsignal.config import settings
from silentsignal.fusion.baseline import Baseline
from silentsignal.sim.scripted import session
from tests.test_smoke import client  # noqa: F401  (fixture: simulate + mock server, temp DB)
from training.build_dataset import build


# ---------- pure logic ----------
def test_clean_actions_and_offset_cap():
    assert care.clean_actions(["Repositioned", "nonsense", "repositioned", "doctor"]) == ["repositioned", "doctor"]
    off = 0.0
    for _ in range(10):
        off = care.next_offset(off)
    assert off == care.MAX_OFFSET


def test_stats_and_hint_never_cite_medication():
    rows = [
        {"actions": ["pain_relief"], "verdict": "pain", "eased": 1, "eased_after_s": 240},
        {"actions": ["pain_relief", "repositioned"], "verdict": "pain", "eased": 1, "eased_after_s": 360},
        {"actions": ["repositioned"], "verdict": "pain", "eased": 0, "eased_after_s": None},
        {"actions": ["family"], "verdict": "false_alarm", "eased": 1, "eased_after_s": 60},   # ignored
        {"actions": ["toileting"], "verdict": "pain", "eased": None, "eased_after_s": None},  # unfinished
    ]
    st = {d["action"]: d for d in care.stats(rows)}
    assert st["pain_relief"]["used"] == 2 and st["pain_relief"]["eased"] == 2 and st["pain_relief"]["medication"]
    assert st["repositioned"]["used"] == 2 and st["repositioned"]["eased"] == 1
    assert "family" not in st and "toileting" not in st
    h = care.hint(care.stats(rows))
    assert h.startswith("previously eased by: repositioned (1/2") and "pain relief" not in h


def test_feedback_session_carries_live_baseline_into_training(tmp_path):
    bl = Baseline.from_values({"pspi": [0.2 + 0.01 * (i % 3) for i in range(30)]})
    frames = session([("strong", 40, 2)], seed=9)
    path = care.write_feedback(tmp_path, "04", frames, bl.to_json(), 2, frames[0]["t"])
    first = json.loads(path.read_text().splitlines()[0])
    assert "baseline" in first and "t" not in first
    df = build(tmp_path)
    assert len(df) == 40 and set(df.label) == {2} and set(df.person) == {"nurse-feedback"}
    assert df.baseline_calibrated.all()


# ---------- end to end through the server (simulated bed 04) ----------
def _until(S, pred, t, limit=400):
    for _ in range(limit):
        S.ward.tick(t)
        t += 1
        if pred():
            return t
    raise AssertionError("condition not reached")


def test_ack_with_care_then_recovery_builds_stats_and_next_alert_hint(client):  # noqa: F811
    c, S = client
    bed = settings.live_bed
    b = S.ward.beds[bed]
    t = _until(S, lambda: b.sm.state == "ALERT", time.time())
    # acknowledge on the test's simulated clock (the API would stamp real time, which the
    # fast-forwarded scripted patient would ignore), then add the care note through the API
    assert S.ward.acknowledge(bed, by="test nurse", t=t)
    r = c.post(f"/api/beds/{bed}/care", json={"actions": ["repositioned"], "verdict": "pain"}).json()
    assert r["ok"] and r["actions"] == ["repositioned"]
    t = _until(S, lambda: b.sm.state == "NORMAL", t)          # eased -> recovered
    cv = c.get(f"/api/beds/{bed}").json()["care"]
    assert cv["stats"][0]["action"] == "repositioned" and cv["stats"][0]["eased"] == 1
    _until(S, lambda: b.sm.state == "ALERT", t, limit=600)    # the demo patient loops into a new episode
    alerts = [e for e in c.get("/api/events", params={"bed": bed}).json()["events"] if e["type"] == "alert"]
    assert alerts[-1].get("care_hint", "").startswith("previously eased by: repositioned (1/1")
    types = [e["type"] for e in c.get("/api/events", params={"bed": bed}).json()["events"]]
    assert "care_noted" in types


def test_false_alarm_raises_bed_threshold_once(client):  # noqa: F811
    c, S = client
    bed = settings.live_bed
    b = S.ward.beds[bed]
    base = b.engine.threshold
    _until(S, lambda: b.sm.state == "ALERT", time.time())
    assert c.post(f"/api/beds/{bed}/ack", json={}).json()["ok"]           # one-click ack, details later
    assert c.post(f"/api/beds/{bed}/care", json={"actions": [], "verdict": "false_alarm"}).json()["ok"]
    assert abs(b.engine.threshold - (base + care.FALSE_ALARM_STEP)) < 1e-9
    c.post(f"/api/beds/{bed}/care", json={"actions": ["other"], "verdict": "false_alarm"})  # same alert again
    assert abs(b.engine.threshold - (base + care.FALSE_ALARM_STEP)) < 1e-9          # not double-counted
    assert S.store.threshold_offset(bed, "sim") == care.FALSE_ALARM_STEP
    assert S.store.threshold_offset(bed, "live") == 0.0                             # demo never touches live
    types = [e["type"] for e in c.get("/api/events", params={"bed": bed}).json()["events"]]
    assert "sensitivity_adjusted" in types and "feedback_saved" not in types        # no training data from sim


def test_care_note_needs_an_acknowledged_alert(client):  # noqa: F811
    c, S = client
    r = c.post(f"/api/beds/{settings.live_bed}/care", json={"actions": ["repositioned"]}).json()
    assert r["ok"] is False
