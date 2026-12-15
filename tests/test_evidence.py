"""Evidence replay: GIF built only from landmark points and signal numbers."""
import time

import pytest
from PIL import Image

from silentsignal.alerts import evidence
from silentsignal.config import settings
from tests.test_smoke import client  # noqa: F401  (fixture: simulate + mock server, temp DB)


def _signals(t_alert, n=30):
    return [{"t": t_alert - n + i, "score": min(1.0, i / n * 1.3), "threshold": 0.45,
             "activations": {"face": i / n, "sound": 0.5, "movement": None, "pulse": 0.2}} for i in range(n + 1)]


def _trace(t_alert):
    face = [[0.4 + 0.002 * k, 0.3 + 0.003 * k] for k in range(120)]
    pose = [[0.5, 0.5]] * 33
    return [{"t": t_alert - 25 + i * 0.2, "face": face, "pose": pose} for i in range(126)]


@pytest.fixture()
def tmp_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path)
    return tmp_path


def test_clip_from_landmarks_and_numbers(tmp_evidence):
    t = 1_765_000_000.0
    path = evidence.render_clip("04", t, "GRIMACE + MOANING", _signals(t), _trace(t))
    assert path and path.parent == tmp_evidence and path.suffix == ".gif"
    with Image.open(path) as im:
        assert im.size == (evidence.W, evidence.H)
        assert im.n_frames >= evidence.CLIP_S * evidence.FPS
    assert path.stat().st_size < 3_000_000


def test_clip_without_landmarks_still_renders(tmp_evidence):
    t = 1_765_000_000.0
    assert evidence.render_clip("04", t, "X", _signals(t), None)


def test_too_little_data_gives_no_clip(tmp_evidence):
    t = 1_765_000_000.0
    assert evidence.render_clip("04", t, "X", _signals(t)[-2:], None) is None


def test_safe_path_refuses_anything_but_a_clip_name(tmp_evidence):
    (tmp_evidence / "bed04_x.gif").write_bytes(b"GIF89a")
    assert evidence.safe_path("bed04_x.gif") is not None
    for bad in ("../.env", "..%2F.env", "bed04_x.png", "", "a/b.gif", "missing.gif"):
        assert evidence.safe_path(bad) is None


def test_alert_produces_a_replay_action_and_serves_it(client, tmp_evidence):  # noqa: F811
    c, S = client
    b = S.ward.beds[settings.live_bed]
    t = time.time()
    for i in range(300):
        S.ward.tick(t + i)
        if b.sm.state == "ALERT":
            break
    deadline = time.time() + 10
    url = None
    while time.time() < deadline and not url:
        evs = c.get("/api/events", params={"bed": settings.live_bed}).json()["events"]
        url = next((e["url"] for e in evs if e.get("action") == "evidence_replay"), None)
        time.sleep(0.1)
    assert url and url.startswith("/api/evidence/")
    r = c.get(url)
    assert r.status_code == 200 and r.headers["content-type"] == "image/gif"
    leak = c.get("/api/evidence/..%2F..%2F.env")                 # never a file outside the clip folder
    assert "GEMINI_API_KEY" not in leak.text and leak.headers["content-type"] != "image/gif"
