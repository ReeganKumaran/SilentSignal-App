"""The phone page (/call) that simulates the nurse's call: serving, acknowledging, and the call log."""
import time

import pytest
from fastapi.testclient import TestClient

from silentsignal.config import settings


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "simulate", True)
    monkeypatch.setattr(settings, "mock_apis", True)
    monkeypatch.setattr(settings, "db_path", tmp_path / "test.db")
    monkeypatch.setattr(settings, "alert_sustain_s", 15)
    monkeypatch.setattr(settings, "strong_pain_sustain_s", 5)
    from silentsignal.alerts import evidence
    from silentsignal.server import app as app_mod

    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path / "evidence")
    dist = tmp_path / "dist"  # a stand-in build, so these tests do not need npm
    (dist / "assets").mkdir(parents=True)
    (dist / "call").mkdir()
    (dist / "index.html").write_text('<script src="/assets/index-abc.js"></script>')
    (dist / "call.html").write_text("<title>phone</title>")
    (dist / "call" / "manifest.webmanifest").write_text("{}")
    monkeypatch.setattr(app_mod, "WEB_DIST", dist)
    with TestClient(app_mod.create_app(start_loop=False, speak=False)) as c:
        yield c, app_mod.S


def alert(S):
    bed, t0 = settings.live_bed, time.time()
    sm = S.ward.beds[bed].sm
    for i in range(200):
        S.ward.tick(t0 + i)
        if sm.state == "ALERT":
            return bed, sm
    raise AssertionError("no alert")


def phone_events(c, bed):
    return [e for e in c.get("/api/events", params={"bed": bed}).json()["events"] if e.get("service") == "phone app"]


def test_call_page_is_served_like_the_dashboard(client):
    from silentsignal.server import app as app_mod

    c, _ = client
    for path in ("/call", "/call/"):
        r = c.get(path)
        assert r.status_code == 200 and "phone" in r.text and r.headers["cache-control"] == "no-cache"
        assert c.get(path, headers={"cf-ray": "x"}).status_code == 403          # public tunnel
    assert TestClient(c.app, client=("8.8.8.8", 5)).get("/call").status_code == 403  # public internet
    assert c.get("/call/manifest.webmanifest").headers["content-type"].startswith("application/manifest+json")
    assert "index-abc.js" in c.get("/").text and app_mod.web_build() == "index-abc.js"
    (app_mod.WEB_DIST / "call.html").unlink()
    assert c.get("/call").status_code == 503                                     # never the dashboard instead


def test_phone_acknowledges_with_channel_and_name(client):
    c, S = client
    bed, sm = alert(S)
    url = f"/api/beds/{bed}/ack"
    assert c.post(url, json={"incident_id": sm.incident_id, "channel": "carrier pigeon"}).status_code == 422
    assert c.post(url, json={"by": "Nurse 1", "channel": "phone"}).status_code == 422       # which alert?
    assert c.post(url, json={"incident_id": "old", "by": "Nurse 1", "channel": "phone"}).status_code == 409
    assert sm.state == "ALERT"
    body = {"incident_id": sm.incident_id, "by": "Nurse 1", "channel": "phone"}
    assert c.post(url, json=body).json() == {"ok": True}
    assert c.post(url, json=body).status_code == 409
    ack = [e for e in c.get("/api/events", params={"bed": bed}).json()["events"] if e["type"] == "acknowledged"]
    assert [(e["by"], e["channel"]) for e in ack] == [("Nurse 1", "phone")]


def test_dashboard_ack_is_still_recorded_as_dashboard(client):
    c, S = client
    bed, sm = alert(S)
    assert c.post(f"/api/beds/{bed}/ack", json={"incident_id": sm.incident_id}).status_code == 200
    ack = [e for e in c.get("/api/events", params={"bed": bed}).json()["events"] if e["type"] == "acknowledged"]
    assert ack[0]["channel"] == "dashboard"


def test_phone_reports_are_logged_once_and_never_change_the_alert(client):
    c, S = client
    bed, sm = alert(S)
    before = (sm.state, sm.ack_t, sm.chain.stopped, sm.chain.contacted)
    for status in ("ringing", "ringing", "missed", "declined", "answered"):
        r = c.post(f"/api/beds/{bed}/phone", json={"incident_id": sm.incident_id, "person": "nurse_1", "status": status})
        assert r.status_code == 200
    assert (sm.state, sm.ack_t, sm.chain.stopped, sm.chain.contacted) == before
    got = phone_events(c, bed)
    assert [e["status"] for e in got] == ["ringing", "missed", "declined", "answered"]
    assert all(e["type"] == "action" and e["person"] == "nurse_1" and e["incident_id"] == sm.incident_id for e in got)
    assert got[0]["action"] == "Nurse 1's phone is ringing"
    # escalation carries on after a decline
    S.ward.tick(sm.alert_t + settings.escalate_nurse2_s + 1)
    assert sm.state == "ESCALATED" and "nurse_2" in sm.chain.contacted


def test_phone_reports_are_validated(client):
    c, S = client
    good = {"incident_id": "x", "person": "nurse_1", "status": "ringing"}
    assert c.post(f"/api/beds/{settings.live_bed}/phone", json=good).status_code == 409    # no alert yet
    bed, sm = alert(S)
    good["incident_id"] = sm.incident_id
    for bad in ({"person": "nurse_9"}, {"status": "acknowledged"}, {"incident_id": ""}, {"incident_id": "x" * 65},
                {"text": "anything"}):
        assert c.post(f"/api/beds/{bed}/phone", json={**good, **bad}).status_code == 422, bad
    assert c.post(f"/api/beds/{bed}/phone", json={**good, "incident_id": "old"}).status_code == 409
    assert c.post(f"/api/beds/{bed}/phone", json={**good, "person": "guardian"}).status_code == 409  # not called yet
    assert c.post("/api/beds/99/phone", json=good).status_code == 409
    other = next(b for b in S.ward.beds if b != bed)
    assert c.post(f"/api/beds/{other}/phone", json=good).status_code == 409
    assert phone_events(c, bed) == []
