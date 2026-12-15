"""Integration layer in MOCK mode: nothing leaves the laptop; templates cover every function."""
import json

import pytest

from silentsignal.alerts.dispatcher import Dispatcher
from silentsignal.config import settings
from silentsignal.integrations import gemini, mocks


@pytest.fixture(autouse=True)
def mock_mode(monkeypatch):
    monkeypatch.setattr(settings, "mock_apis", True)
    mocks.RECENT.clear()


EV = {"bed": "04", "t": 1_765_000_000.0, "type": "alert", "level": "strong_pain", "confidence": "high", "score": 0.91,
      "reasons": ["grimace: brow lowered + eyes squeezed", "groaning 30 s", "restless", "HR 72→96 bpm"],
      "headline": "GRIMACE + MOANING + RESTLESSNESS", "duration_s": 45, "frame": {"face": {"pspi": 0.6}}}


def test_payload_is_whitelisted_json_only():
    p = gemini.event_payload(EV)
    assert "frame" not in p and "t" not in p
    json.dumps(p)  # serialisable, numbers and tags only


def test_templates():
    assert gemini.template_nurse(EV) == ("Bed 04: grimace: brow lowered + eyes squeezed + groaning 30 s + restless + "
                                          "HR 72→96 bpm for 45 s. High confidence.")
    for lang in ("en", "ta", "hi"):
        txt = gemini.template_guardian(EV, lang)
        assert "04" in txt and len(txt) > 40
    assert "Shift summary: 1 alert(s)" in gemini.template_summary([EV])


def test_writer_falls_back_in_mock_mode():
    w = gemini.GeminiWriter()
    text, src = w.nurse_reason(EV)
    assert src == "template" and text.startswith("Bed 04")
    text, src = w.guardian_update(EV, "ta")
    assert src == "template"


def test_dispatcher_full_chain_in_mock_mode():
    actions = []
    d = Dispatcher(on_action=lambda bed, a: actions.append(a), speak=False)
    d.handle(EV)
    for target in ("nurse_1", "nurse_2", "guardian"):
        d.handle({**EV, "type": "escalate", "target": target})
    d.handle({**EV, "type": "acknowledged", "by": "nurse_2", "channel": "phone", "response_s": 130})
    d.handle({**EV, "type": "recovered", "message": "pain eased after 3 min"})
    d.flush()
    names = [a["action"] for a in actions]
    assert names[:2] == ["nurse_reason", "alert_message"]
    assert ["call_nurse_1", "call_nurse_2", "call_guardian"] == [n for n in names if n.startswith("call_")]
    assert names.count("guardian_voice_note") == 2  # on escalation and after recovery
    assert "ack_message" in names and "recovery_message" in names
    calls = [m for m in mocks.RECENT if m["action"] == "outbound_call"]
    assert calls[0]["vars"]["bed"] == "04" and calls[0]["vars"]["reason"].startswith("Bed 04")
