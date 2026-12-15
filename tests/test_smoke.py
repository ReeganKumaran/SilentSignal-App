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
    monkeypatch.setattr(settings, "alert_sustain_s", 15)       # the defaults, whatever this laptop's .env says
    monkeypatch.setattr(settings, "strong_pain_sustain_s", 5)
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
    headers = {"x-silentsignal-token": "s3cret"}
    assert c.post("/webhooks/ack", json={"bed": bed}, headers=headers).json()["ok"] is False
    incident = S.ward.beds[bed].sm.incident_id
    r = c.post("/webhooks/ack", json={"bed": bed, "incident_id": incident}, headers=headers).json()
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


def test_tunnel_cannot_open_the_live_websocket(client):
    from starlette.websockets import WebSocketDisconnect

    c, _ = client
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws", headers={"cf-connecting-ip": "1.2.3.4"}) as ws:
            ws.receive_json()
    with c.websocket_connect("/ws") as ws:  # the local dashboard still connects
        assert ws.receive_json()["type"] == "hello"


def test_fast_mesh_stream_never_pushes_out_alerts():
    import asyncio
    import json

    from silentsignal.server.ws import Hub

    class SlowClient:
        def __init__(self):
            self.got = []

        async def send_text(self, data):
            await asyncio.sleep(0.02)
            self.got.append(json.loads(data))

    async def run():
        hub, c = Hub(), SlowClient()
        hub.bind(asyncio.get_running_loop())
        hub.clients.add(c)
        hub.broadcast({"type": "event", "n": 1})
        for i in range(5000):  # far more than the queue holds
            hub.broadcast_latest("mesh", {"type": "mesh", "i": i})
        hub.broadcast({"type": "event", "n": 2})
        await asyncio.sleep(0.3)
        await hub.stop()
        return c.got

    got = asyncio.run(run())
    assert [m["n"] for m in got if m["type"] == "event"] == [1, 2]
    mesh = [m["i"] for m in got if m["type"] == "mesh"]
    assert len(mesh) <= 2 and mesh[-1] == 4999  # old dots are skipped, the newest one arrives


def test_server_tells_tabs_which_dashboard_build_is_current(client):
    from silentsignal.server import app as app_mod

    c, _ = client
    with c.websocket_connect("/ws?build=index-old.js") as ws:
        assert ws.receive_json()["build"] == app_mod.web_build()
    if app_mod.WEB_DIST.exists():
        assert app_mod.web_build().startswith("index-")
        assert c.get("/").headers["cache-control"] == "no-cache"


def test_only_the_local_network_gets_in_and_ipv6_is_served():
    import socket

    from fastapi import FastAPI

    from silentsignal.server.app import LocalNetworkOnly, listen_sockets

    for ok in ("127.0.0.1", "::1", "172.20.10.2", "192.168.1.5", "fe80::1%en0", "testclient"):
        assert LocalNetworkOnly.allowed(ok), ok
    for bad in ("8.8.8.8", "2600:1:2:3:a:b:c:d"):
        assert not LocalNetworkOnly.allowed(bad), bad
    mac = "2600:1:2:3:e:f:1:2"                      # an iPhone hotspot: one shared /64 block
    assert LocalNetworkOnly.allowed("2600:1:2:3:a:b:c:d", mac)
    assert not LocalNetworkOnly.allowed("2600:1:2:4::1", mac)
    assert not LocalNetworkOnly.allowed("8.8.8.8", mac) and not LocalNetworkOnly.allowed("8.8.8.8", "8.8.8.9")
    app = FastAPI()
    app.add_middleware(LocalNetworkOnly)
    app.get("/x")(lambda: {"ok": True})
    assert TestClient(app, client=("2600:1::1", 5)).get("/x").status_code == 403
    assert TestClient(app, client=("fe80::1", 5)).get("/x").status_code == 200
    socks = listen_sockets("0.0.0.0", 0)
    assert {s.family for s in socks} == {socket.AF_INET, socket.AF_INET6}
    assert [s.family for s in listen_sockets("127.0.0.1", 0)] == [socket.AF_INET]
    for s in socks:
        s.close()


def test_public_demo_opens_the_tunnel_only_for_simulated_data(client, monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    c, _ = client
    cf, bed = {"cf-connecting-ip": "1.2.3.4"}, settings.live_bed
    assert c.get("/api/beds", headers=cf).status_code == 403                                  # off by default
    monkeypatch.setattr(settings, "public_demo_wanted", True)
    assert c.get("/api/beds", headers=cf).status_code == 200
    with c.websocket_connect("/ws", headers=cf) as ws:
        assert ws.receive_json()["simulate"] is True
    assert c.post(f"/api/beds/{bed}/ack", json={"incident_id": "x"}, headers=cf).status_code == 409
    for path in ("/api/pulse", f"/api/beds/{bed}/calibrate", "/api/summary", f"/api/beds/{bed}/scale"):
        assert c.post(path, json={}, headers=cf).status_code == 403, path
    for real in ("simulate", "mock_apis"):                                                     # real data or real calls
        with monkeypatch.context() as m:
            m.setattr(settings, real, False)
            assert c.get("/api/beds", headers=cf).status_code == 403
            with pytest.raises(WebSocketDisconnect):
                with c.websocket_connect("/ws", headers=cf) as ws:
                    ws.receive_json()


def test_saving_a_key_replaces_only_its_own_line(tmp_path):
    from silentsignal.set_key import save

    p = tmp_path / ".env"
    p.write_text("GEMINI_API_KEY=            # writes the text\nSIMULATE=1\n")
    save(p, "GEMINI_API_KEY", "new.key-1")
    save(p, "TWILIO_AUTH_TOKEN", "abc")
    assert p.read_text() == "GEMINI_API_KEY=new.key-1            # writes the text\nSIMULATE=1\nTWILIO_AUTH_TOKEN=abc\n"
