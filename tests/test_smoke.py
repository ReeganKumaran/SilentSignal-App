import time

import pytest
from fastapi.testclient import TestClient

from silentsignal.config import settings


def test_config_loads():
    assert settings.live_bed
    assert settings.alert_sustain_s > 0


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "simulate", True)
    monkeypatch.setattr(settings, "mock_apis", True)
    monkeypatch.setattr(settings, "db_path", tmp_path / "test.db")
    monkeypatch.setattr(settings, "webhook_secret", "s3cret")
    from silentsignal.alerts import evidence

    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path / "evidence")  # test clips never touch data/
    from silentsignal.server import app as app_mod

    app = app_mod.create_app(start_loop=False, speak=False)
    with TestClient(app) as c:
        yield c, app_mod.S


def test_health_and_beds(client):
    c, S = client
    assert c.get("/api/health").json()["simulate"] is True
    S.ward.tick(time.time())
    beds = c.get("/api/beds").json()
    assert beds["live_bed"] == settings.live_bed
    assert len(beds["beds"]) >= 5
    d = c.get(f"/api/beds/{settings.live_bed}").json()
    assert {"score", "level", "reasons", "raw", "state"} <= set(d)


def test_scripted_demo_alert_ack_via_phone_webhook(client):
    c, S = client
    bed = settings.live_bed
    t0 = time.time()
    t = t0
    while S.ward.beds[bed].sm.state not in ("ALERT", "ESCALATED") and t - t0 < 200:
        S.ward.tick(t)
        t += 1
    assert S.ward.beds[bed].sm.state == "ALERT"
    assert c.post("/webhooks/ack", json={"bed": bed}).status_code == 401           # no token
    r = c.post("/webhooks/ack", json={"bed": bed}, headers={"x-silentsignal-token": "s3cret"}).json()
    assert r["ok"] is True
    assert S.ward.beds[bed].sm.state == "ACKNOWLEDGED"
    S.ward.dispatcher.flush()
    types = [e["type"] for e in c.get("/api/events", params={"bed": bed}).json()["events"]]
    assert "alert" in types and "acknowledged" in types and "action" in types


def test_pi_endpoint_and_status(client):
    c, S = client
    S.ward.tick(time.time())
    r = c.post("/api/pulse", json={"bed": settings.live_bed,
                                   "pulse": {"bpm": 88, "rmssd_ms": 30, "quality": "good", "present": True}}).json()
    assert r["text"].startswith(f"BED {settings.live_bed}") and "buzzer" in r
    assert S.ward.pulse.online(settings.live_bed)


def test_summary_and_calibrate(client):
    c, S = client
    assert c.post(f"/api/beds/{settings.live_bed}/calibrate").json()["ok"] is True
    s = c.post("/api/summary").json()
    assert s["source"] == "template" and s["text"].startswith("Shift summary")


def test_websocket_hello(client):
    c, S = client
    with c.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["live_bed"] == settings.live_bed


def test_simulated_ward_beds_do_not_stay_alerting(client):
    c, S = client
    t = time.time()
    longest: dict[str, float] = {}
    since: dict[str, float] = {}
    for i in range(900):
        S.ward.tick(t + i)
        for b in S.ward.beds.values():
            if b.live:
                continue
            if b.sm.state in ("ALERT", "ESCALATED"):
                since.setdefault(b.id, t + i)
                longest[b.id] = max(longest.get(b.id, 0), t + i - since[b.id])
            else:
                since.pop(b.id, None)
    assert all(v <= 90 for v in longest.values()), longest
    assert "02" not in longest and "06" not in longest  # drift beds only reach the watch band


def test_hello_includes_recent_score_history(client):
    c, S = client
    t = time.time()
    for i in range(5):
        S.ward.tick(t + i)
    with c.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
    assert len(hello["history"]) == 5 and {"t", "score", "threshold", "rising", "state"} <= set(hello["history"][0])


def test_no_path_traversal_out_of_the_dashboard_folder(client):
    c, S = client
    from silentsignal.server.app import WEB_DIST

    if not WEB_DIST.exists():
        return
    for url in ("/..%2F..%2F.env", "/..%2F..%2FMakefile", "/%2e%2e/%2e%2e/Makefile", "/..%2F..%2Fsilentsignal%2Fconfig.py"):
        r = c.get(url)
        assert r.status_code == 200 and '<div id="root">' in r.text, url      # falls back to the dashboard page
        assert "GEMINI_API_KEY" not in r.text and "PY :=" not in r.text and "load_dotenv" not in r.text


def test_public_tunnel_only_reaches_webhooks(client):
    c, S = client
    for h in ({"cf-connecting-ip": "1.2.3.4"}, {"ngrok-trace-id": "x"}, {"x-forwarded-for": "1.2.3.4"}):
        assert c.get("/api/beds", headers=h).status_code == 403
        assert c.get("/", headers=h).status_code == 403
        assert c.post(f"/api/beds/{settings.live_bed}/ack", json={}, headers=h).status_code == 403
        assert c.post("/webhooks/ack", json={"bed": settings.live_bed}, headers=h).status_code == 401  # reaches handler
    assert c.get("/api/beds").status_code == 200                                                    # local still fine
