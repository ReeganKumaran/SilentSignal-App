import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pi"))

from silentsignal.features import audio, face, pose  # noqa: E402
from silentsignal.features.common import EMA, SustainTimer  # noqa: E402
from silentsignal.features.pulse_client import PulseClient  # noqa: E402


# ---------- face ----------
def test_action_units_mapping():
    bs = {"browDownLeft": 0.8, "browDownRight": 0.6, "eyeSquintLeft": 0.2, "eyeSquintRight": 0.2,
          "cheekSquintLeft": 0.5, "cheekSquintRight": 0.3, "noseSneerLeft": 0.1, "noseSneerRight": 0.1,
          "mouthUpperUpLeft": 0.3, "mouthUpperUpRight": 0.5, "eyeBlinkLeft": 0.9, "eyeBlinkRight": 0.7}
    au = face.action_units(bs)
    assert au["brow_down"] == pytest.approx(0.7)
    assert au["eye_squint"] == pytest.approx(0.4)      # max(eyeSquint 0.2, cheekSquint 0.4)
    assert au["nose_upper_lip"] == pytest.approx(0.4)  # max(noseSneer 0.1, mouthUpperUp 0.4)
    assert au["blink"] == pytest.approx(0.8)


def test_pspi_range_and_order():
    assert face.pspi(0, 0, 0, 0) == 0
    assert face.pspi(1, 1, 1, 1) == 1
    calm = face.pspi(0.1, 0.1, 0.05, 0)
    grimace = face.pspi(0.7, 0.6, 0.4, 0)
    assert 0 <= calm < grimace <= 1


# ---------- helpers ----------
def test_ema_converges():
    e = EMA(tau=1.0)
    for i in range(100):
        e.update(1.0, i * 0.1)
    assert e.value == pytest.approx(1.0)


def test_sustain_timer():
    s = SustainTimer()
    assert s.update(True, 0) == 0
    assert s.update(True, 4) == 4
    assert s.update(False, 5) == 0
    assert s.held(6) == 0


# ---------- pose ----------
def test_landmark_energy_and_normalise():
    prev = np.array([[0, 0], [100, 0]], float)
    cur = prev + [[10, 0], [10, 0]]
    vis = np.array([1, 1], float)
    e = pose.landmark_energy(prev, cur, vis, sw=100, dt=0.1)  # 10 px / 100 px / 0.1 s = 1 sw/s
    assert e == pytest.approx(1.0)
    assert pose.normalise_energy(0) == 0
    assert 0.5 < pose.normalise_energy(1.0) < 1


def test_hand_near_torso():
    px = np.zeros((33, 2))
    vis = np.zeros(33)
    px[pose.L_SH], px[pose.R_SH] = [300, 200], [200, 200]
    vis[[pose.L_SH, pose.R_SH, pose.L_WR, pose.R_WR]] = 1
    px[pose.L_WR], px[pose.R_WR] = [600, 50], [0, 50]          # hands up and away
    assert not pose.hand_near_torso(px, vis, sw=100)
    px[pose.L_WR] = [255, 305]                                  # on the belly (estimated abdomen)
    assert pose.hand_near_torso(px, vis, sw=100)


def test_frame_diff_energy():
    a = np.zeros((120, 160), np.uint8)
    b = a.copy()
    assert pose.frame_diff_energy(a, b) == 0
    b[:60] = 200
    assert pose.frame_diff_energy(a, b) == 1.0


# ---------- audio ----------
def test_yamnet_groups_resolved_by_name():
    names = audio.load_class_map()
    assert len(names) == 521
    g = audio.resolve_groups(names)
    assert names[g["groan"][0]] == "Groan"
    assert names[g["scream"][0]] == "Screaming"
    assert "Crying, sobbing" in [names[i] for i in g["cry"]]


def test_loudness_db():
    assert audio.loudness_db(np.zeros(100)) < -150
    assert audio.loudness_db(np.ones(100)) == pytest.approx(0, abs=0.01)
    assert audio.loudness_db(0.1 * np.ones(100)) == pytest.approx(-20, abs=0.01)


# ---------- pulse (Pi DSP) ----------
def synthetic_ppg(bpm=72, seconds=40, fs=250, noise=0.01, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * fs)) / fs
    x = np.full_like(t, 1.65)
    beat = 0.5
    ibis = []
    while beat < seconds:
        x += 0.4 * np.exp(-((t - beat) ** 2) / (2 * 0.04 ** 2))           # systolic peak
        x += 0.12 * np.exp(-((t - beat - 0.3) ** 2) / (2 * 0.05 ** 2))    # dicrotic wave
        ibi = 60 / bpm * (1 + 0.03 * rng.standard_normal())
        ibis.append(ibi)
        beat += ibi
    return x + noise * rng.standard_normal(len(t)), ibis


def test_pulse_bpm_and_quality():
    from pulse import PulseProcessor

    x, _ = synthetic_ppg(bpm=72)
    p = PulseProcessor()
    block = 50
    for i in range(0, len(x), block):
        p.push(x[i:i + block], (i + block - 1) / 250)
    m = p.metrics(len(x) / 250)
    assert m["quality"] == "good"
    assert m["bpm"] == pytest.approx(72, abs=4)
    assert m["rmssd_ms"] is not None and 5 < m["rmssd_ms"] < 150


def test_pulse_no_contact():
    from pulse import PulseProcessor

    rng = np.random.default_rng(1)
    x = 1.65 + 0.002 * rng.standard_normal(250 * 10)
    p = PulseProcessor()
    p.push(x, len(x) / 250)
    m = p.metrics(len(x) / 250)
    assert m["quality"] == "no_contact" and m["bpm"] is None and m["present"] is False


def test_pulse_client_timeout():
    c = PulseClient(timeout_s=5)
    assert c.snapshot("04", t=100)["present"] is False
    c.update("04", {"bpm": 80, "quality": "good"}, t=100)
    assert c.snapshot("04", t=103)["present"] is True
    assert c.snapshot("04", t=106)["present"] is False


def test_lost_microphone_is_never_analysed_as_old_sound_and_is_reopened():
    import threading
    import time

    import numpy as np

    from silentsignal.capture.live import LiveSource

    class DeadMic:
        name, restarts, ok = "iPhone Microphone", 0, False

        def alive(self, t):
            return self.ok

        def window(self, n):
            return np.full(n, 0.1, np.float32)  # old sound still sitting in the buffer

        def restart(self):
            self.restarts += 1
            self.ok = True

    class Audio:
        heard, processed, lost_calls = None, 0, 0

        def lost(self):
            self.lost_calls += 1

        def process(self, x, t):
            assert src.mic.ok, "old sound was analysed"
            self.processed += 1
            self.heard = ("Speech", 0.9)
            return {"present": True}

    src = LiveSource(use_camera=False, use_mic=False)
    src.mic, src.audio, sent = DeadMic(), Audio(), []
    src.on_sound = sent.append
    th = threading.Thread(target=src._audio_loop, daemon=True)
    th.start()
    time.sleep(0.6)
    src._stop.set()
    th.join(2)
    assert sent[0]["status"] == "no audio" and sent[0]["db"] is None
    assert src.mic.restarts == 1 and src.audio.processed >= 1 and src.status["mic"] == "on"
    assert sent[-1]["db"] == -20.0 and sent[-1]["heard"] == "Speech"
    assert all(not isinstance(v, (list, np.ndarray)) for m in sent for v in m.values())  # numbers and names, never audio
