"""Contactless heart rate (rPPG): estimator on synthetic colour traces, and the ward's substitution rule."""
import numpy as np
import pytest

from silentsignal.features.rppg import RPPG, estimate_bpm
from silentsignal.server.ward import camera_pulse


def trace(bpm, seconds=10, fps=30, noise=0.35, seed=0):
    rng = np.random.default_rng(seed)
    ts = np.arange(0, seconds, 1 / fps)
    pulse = np.sin(2 * np.pi * bpm / 60 * ts)
    rgb = (np.array([180.0, 120.0, 100.0]) + np.outer(pulse, [0.25, 0.6, 0.3])
           + rng.normal(0, noise, (len(ts), 3)) + np.outer(np.sin(2 * np.pi * 0.1 * ts), [3, 2, 2]))
    return ts, rgb


@pytest.mark.parametrize("bpm", [55, 72, 95, 120])
def test_recovers_heart_rate_from_skin_colour(bpm):
    r = estimate_bpm(*trace(bpm))
    assert r["present"] and abs(r["bpm"] - bpm) <= 3


def test_noise_is_not_reported_as_a_pulse():
    ts = np.arange(0, 10, 1 / 30)
    rgb = np.array([180.0, 120.0, 100.0]) + np.random.default_rng(1).normal(0, 0.5, (len(ts), 3))
    assert estimate_bpm(ts, rgb)["present"] is False


def test_too_short_or_too_sparse_gives_nothing():
    ts, rgb = trace(72, seconds=5)
    assert estimate_bpm(ts, rgb)["bpm"] is None
    ts, rgb = trace(72, fps=6)
    assert estimate_bpm(ts, rgb)["bpm"] is None


def test_movement_vetoes_the_estimate():
    r = RPPG()
    ts, rgb = trace(72)
    r.buf.extend(zip(ts, rgb))
    assert r.estimate(ts[-1], movement_energy=0.1)["present"] is True
    assert r.estimate(ts[-1], movement_energy=0.6)["present"] is False


def test_camera_pulse_only_when_pi_offline_and_reliable():
    good = {"pulse_cam": {"bpm": 74.0, "snr_db": 4.0, "present": True}}
    assert camera_pulse(good, pi_online=False)["source"] == "camera"
    assert camera_pulse(good, pi_online=True) is None
    assert camera_pulse({"pulse_cam": {"bpm": 74.0, "snr_db": 0.5, "present": False}}, pi_online=False) is None
    assert camera_pulse({}, pi_online=False) is None
