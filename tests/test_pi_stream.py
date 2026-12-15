"""Live ADC waveform from the Pi: validation, clock mapping, the agent's packet, the API path."""
import sys
import time
from pathlib import Path

import numpy as np

from silentsignal.config import settings
from silentsignal.features.pi_stream import PiStream, clean_wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pi"))


def test_clean_wave_rejects_junk():
    assert clean_wave({"fs": 50, "t_end": 10.0, "y": [0.1, 0.2], "beats": [9.5]})["y"] == [0.1, 0.2]
    assert clean_wave({"fs": 50, "t_end": 10.0, "y": ["x"]}) is None
    assert clean_wave({"fs": 50, "t_end": 10.0, "y": [float("nan")]}) is None
    assert clean_wave({"fs": 50, "t_end": 10.0, "y": [0.0] * 5000}) is None      # too big
    assert clean_wave({"fs": 5000, "t_end": 10.0, "y": [0.0]}) is None           # silly rate
    assert clean_wave("nope") is None


def test_pi_clock_is_mapped_to_laptop_clock_and_never_goes_backwards():
    s = PiStream()
    pi_clock_behind = 1000.0  # the Pi has no RTC: its clock may be far off
    recv = 5000.0
    m1 = s.ingest("04", {"wave": {"fs": 50, "t_end": recv - pi_clock_behind, "y": [0.0] * 25,
                                  "beats": [recv - pi_clock_behind - 0.1]}}, recv=recv)
    assert abs(m1["pts"][-1][0] - recv) < 1e-6 and len(m1["pts"]) == 25
    assert abs(m1["beats"][0] - (recv - 0.1)) < 1e-6
    # next packet arrives late (network delay): timestamps still follow the Pi's own spacing
    m2 = s.ingest("04", {"wave": {"fs": 50, "t_end": recv - pi_clock_behind + 0.5, "y": [1.0] * 25,
                                  "beats": [recv - pi_clock_behind - 0.1]}}, recv=recv + 0.9)
    assert abs(m2["pts"][-1][0] - (recv + 0.5)) < 1e-6
    assert m2["beats"] == []                                    # same beat is not sent twice
    assert m2["pts"][0][0] > m1["pts"][-1][0]
    snap = s.snapshot("04")
    assert len(snap["pts"]) == 50 and len(snap["beats"]) == 1
    info = s.info("04", online=True, t=recv + 1)
    assert info["seen"] and info["streaming"]


def test_agent_packet_from_fake_sensor_round_trips():
    from agent import FakeSampler, Wave
    from pulse import PulseProcessor

    sampler, proc, wave = FakeSampler(), PulseProcessor(), Wave()
    sampler.read_block = _no_sleep(sampler)
    t = 1000.0
    for _ in range(60):  # 12 s
        block, _ = sampler.read_block(0.2)
        t += 0.2
        wave.add(block, proc.push(block, t), t)
    pkt = wave.drain(list(proc.beats), "fake")
    assert pkt["wave"]["fs"] == 50 and len(pkt["wave"]["y"]) == 500           # 10 s kept at 50 samples/s
    assert pkt["wave"]["beats"] and pkt["sensor"]["source"] == "fake"
    assert 1.5 < pkt["sensor"]["dc_v"] < 2.0
    assert clean_wave(pkt["wave"]) is None                                      # 10 s backlog is over the cap...
    pkt["wave"]["y"] = pkt["wave"]["y"][-25:]
    assert clean_wave(pkt["wave"]) is not None                                  # ...a normal 0.5 s packet passes
    assert 70 < proc.metrics(t)["bpm"] < 82


def _no_sleep(sampler):
    FakeSampler_read = type(sampler).read_block

    def read_block(seconds=0.2):
        import time as _t
        real = _t.sleep
        _t.sleep = lambda s: None
        try:
            return FakeSampler_read(sampler, seconds)
        finally:
            _t.sleep = real
    return read_block


def test_pulse_endpoint_broadcasts_waveform_but_never_stores_it(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(settings, "simulate", True)
    monkeypatch.setattr(settings, "mock_apis", True)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.db")
    from silentsignal.alerts import evidence
    from silentsignal.server import app as app_mod

    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path / "evidence")
    app = app_mod.create_app(start_loop=False, speak=False)
    sent = []
    with TestClient(app) as c:
        S = app_mod.S
        S.ward.broadcast = sent.append
        bed = settings.live_bed
        now = time.time()
        body = {"bed": bed, "pulse": {"bpm": 74, "rmssd_ms": 40, "quality": "good", "present": True},
                "wave": {"fs": 50, "t_end": now, "y": list(np.sin(np.arange(25) / 4).round(3)), "beats": [now - 0.3]},
                "sensor": {"source": "ads1115", "rate": 249.6, "dc_v": 1.71, "swing_v": 0.4, "errors": 0, "host": "benx"}}
        r = c.post("/api/pulse", json=body).json()
        assert r["bed"] == bed or r["text"].startswith(f"BED {bed}")
        assert any(m.get("type") == "pi_wave" and len(m["pts"]) == 25 for m in sent)
        S.ward.tick(time.time())
        d = c.get(f"/api/beds/{bed}").json()
        assert d["pi"]["online"] and d["pi"]["source"] == "ads1115" and d["pi"]["rate"] == 249.6
        assert d["raw"]["bpm"] == 74
        frames = S.store.frames_between(bed, now - 60, now + 60)
        assert frames and all(not {"wave", "y", "pts", "sensor"} & set(f.get("pulse") or {}) and "wave" not in f for f in frames)
        assert c.post("/api/pulse", json=[1, 2]).status_code == 400
        with c.websocket_connect("/ws") as ws:
            hello = ws.receive_json()
            assert len(hello["pi_wave"]["pts"]) == 25
