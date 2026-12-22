"""Bad input and failing parts around the ward loop: the loop itself, and the alerts, must go on."""
import asyncio
import json
import os
import sqlite3
import time

import pytest

from silentsignal.config import settings
from silentsignal.features.pulse_client import clean_pulse
from tests.test_smoke import client  # noqa: F401  (fixture: simulate + mock server, temp DB)


def test_pulse_numbers_are_checked():
    good = {"bpm": 72.5, "rmssd_ms": 40, "quality": "good", "amplitude_v": 0.3, "present": True}
    assert clean_pulse(good) == good
    for bad in ("72", [72], None, True, float("nan"), float("inf"), 9999, -5):
        assert clean_pulse({**good, "bpm": bad})["bpm"] is None, bad
    assert clean_pulse({"quality": ["good"], "junk": "x" * 1000}) == {}


@pytest.mark.parametrize("bpm", ["abc", [1], float("nan"), 1e9])
def test_a_broken_pulse_reading_never_stops_the_ward_loop(client, bpm):  # noqa: F811
    c, S = client
    bed = settings.live_bed
    body = json.dumps({"bed": bed, "pulse": {"bpm": bpm, "quality": "good", "present": True}})  # NaN is sent as NaN
    assert c.post("/api/pulse", content=body).status_code == 200
    msg = S.ward.tick(time.time())
    assert msg["live"]["raw"]["bpm"] is None and len(msg["beds"]) == len(S.ward.beds)
    json.dumps(msg, default=str, allow_nan=False)  # a browser cannot read NaN


def test_malformed_requests_are_refused_not_crashed_on(client):  # noqa: F811
    c, _ = client
    bed = settings.live_bed
    token = {"x-silentsignal-token": "s3cret", "x-telegram-bot-api-secret-token": "s3cret"}
    for path in (f"/api/beds/{bed}/care", f"/api/beds/{bed}/scale", "/api/pulse", "/webhooks/telegram"):
        for content in (b"{oops", b"[1]"):
            assert c.post(path, content=content, headers=token).status_code in (400, 422), (path, content)
    for content in (b"{oops", b"[1]"):
        r = c.post("/webhooks/ack", content=content, headers=token)
        assert r.status_code == 200 and r.json()["ok"] is False
    assert c.post(f"/api/beds/{bed}/care", json={"actions": 5}).status_code == 422
    assert c.post(f"/api/beds/{bed}/scale", json={"scale": "nope"}).status_code == 400
    assert c.post(f"/api/beds/{bed}/scale", json={"scale": "FLACC"}).json() == {"ok": True}
    assert c.get("/api/events", params={"limit": -1}).status_code == 422
    assert c.post("/api/summary", params={"hours": 0}).status_code == 422


def test_unknown_api_address_is_a_404_not_the_dashboard(client):  # noqa: F811
    c, _ = client
    assert c.get("/api/nope").status_code == 404
    assert c.get("/webhooks/nope").status_code == 404


def test_one_stuck_phone_does_not_hold_back_the_others(monkeypatch):
    from silentsignal.server import ws

    monkeypatch.setattr(ws, "SEND_TIMEOUT_S", 0.05)

    class Page:
        def __init__(self, stuck):
            self.stuck, self.got, self.closed = stuck, [], False

        async def send_text(self, data):
            if self.stuck:
                await asyncio.sleep(3600)
            self.got.append(json.loads(data)["n"])

        async def close(self, code=1000):
            self.closed = True

    async def run():
        hub, stuck, ok = ws.Hub(), Page(True), Page(False)
        hub.bind(asyncio.get_running_loop())
        hub.clients |= {stuck, ok}
        for n in range(3):
            hub.broadcast({"type": "event", "n": n})
        await asyncio.sleep(0.4)
        left = set(hub.clients)
        await hub.stop()
        return stuck, ok, left

    stuck, ok, left = asyncio.run(run())
    assert ok.got == [0, 1, 2] and left == {ok}
    assert stuck.closed  # so that page notices and connects again


def test_alerts_still_fire_while_the_database_is_locked(client):  # noqa: F811
    c, S = client
    b = S.ward.beds[settings.live_bed]
    t = time.time()
    while b.sm.state == "NORMAL":  # up to the first signs, with a working database
        S.ward.tick(t)
        t += 1
    S.store._db.execute("PRAGMA busy_timeout = 1")  # do not wait half a second for every write in this test
    other = sqlite3.connect(settings.db_path, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")  # e.g. somebody edits the file in a database viewer
    try:
        for _ in range(120):
            S.ward.tick(t)
            t += 1
            if b.sm.state == "ALERT":
                break
        assert b.sm.state == "ALERT"
        assert S.ward.acknowledge(b.id, by="nurse", t=t, incident_id=b.sm.incident_id)
    finally:
        other.execute("ROLLBACK")
        other.close()
    S.ward.dispatcher.flush()
    S.ward.tick(t + 1)
    assert S.store.frames_between(b.id, t, t + 2)  # recording goes on afterwards


def test_old_evidence_clips_are_deleted_while_the_server_runs(client, tmp_path):  # noqa: F811
    c, S = client
    folder = tmp_path / "evidence"
    folder.mkdir(exist_ok=True)
    old, new = folder / "bed04_old.gif", folder / "bed04_new.gif"
    for p, age_h in ((old, 25), (new, 1)):
        p.write_bytes(b"GIF89a")
        os.utime(p, (time.time() - age_h * 3600,) * 2)
    S.ward._cleaned_t = time.time() - 4000  # an hour has passed since the last clean-up
    S.ward.tick(time.time())
    assert not old.exists() and new.exists()


def test_dashboard_gets_the_configured_escalation_times(client, monkeypatch):  # noqa: F811
    c, S = client
    monkeypatch.setattr(settings, "escalate_nurse2_s", 45)
    monkeypatch.setattr(settings, "escalate_guardian_s", 90)
    S.ward.tick(time.time())
    chain = c.get(f"/api/beds/{settings.live_bed}").json()["state"]["chain"]
    assert chain == [{"target": "nurse_1", "after_s": 0}, {"target": "nurse_2", "after_s": 45},
                     {"target": "guardian", "after_s": 90}]
