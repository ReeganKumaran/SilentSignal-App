import time

import pytest

from silentsignal.config import settings
from tests.test_smoke import client  # noqa: F401


@pytest.fixture()
def alert(client, monkeypatch):  # noqa: F811
    c, S = client
    monkeypatch.setattr(settings, "central_alarm_s", 45)
    bed, t = settings.live_bed, time.time()
    b = S.ward.beds[bed]
    while b.sm.state != "ALERT":
        S.ward.tick(t)
        t += 1
    return c, S.ward, b, t


def run(ward, t, seconds):
    for _ in range(seconds):
        ward.tick(t)
        t += 1
    return t


def on(ward, b):
    d = ward.detail(b.id)
    assert bool(d["central_alarm"]) == ward.pi_status(b.id)["buzzer"]
    return d["central_alarm"]


def test_alarm_when_nobody_picks_up_and_silent_after_acknowledgement(alert):
    _, ward, b, t = alert
    t = run(ward, t, 40)
    assert not on(ward, b)
    t = run(ward, t, 8)
    assert "no answer" in on(ward, b)["why"]
    assert ward.acknowledge(b.id, t=t)
    assert not on(ward, b)                                                      # at once, not on the next tick
    run(ward, t, 3)
    assert b.alarm is None


@pytest.mark.parametrize("status", ["missed", "declined"])
def test_alarm_at_once_when_the_called_nurse_does_not_take_the_call(alert, status):
    c, ward, b, t = alert
    assert ward.record_phone(b.id, b.sm.incident_id, "nurse_1", status, service="twilio")
    run(ward, t, 1)
    assert on(ward, b)["why"] == "Nurse 1 did not take the call"
    events = [e for e in c.get("/api/events", params={"bed": b.id}).json()["events"] if e["type"] == "central_alarm"]
    assert len(events) == 1


def test_a_nurse_who_answered_gets_time_until_the_next_step(alert):
    _, ward, b, t = alert
    ward.record_phone(b.id, b.sm.incident_id, "nurse_1", "answered")
    t = run(ward, t, 60)
    assert not on(ward, b)
    run(ward, t, 70)                                                            # escalated to Nurse 2 at 2 min
    assert b.sm.state == "ESCALATED" and on(ward, b)


def test_twilio_call_result(monkeypatch):
    from silentsignal.integrations import twilio_call

    states = iter(["queued", "ringing", "no-answer", "in-progress"])
    monkeypatch.setattr(twilio_call.time, "sleep", lambda s: None)
    monkeypatch.setattr(twilio_call.httpx, "get",
                        lambda *a, **k: type("R", (), {"json": lambda self: {"status": next(states)}})())
    assert twilio_call.wait_result("CA1") == "missed"
    assert twilio_call.wait_result("CA2") == "answered"
