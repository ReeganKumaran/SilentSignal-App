import xml.dom.minidom
import pytest

from silentsignal.config import settings
from silentsignal.integrations import elevenlabs, twilio_call
from tests.test_smoke import client  # noqa: F401

VARS = {"bed": "04", "callee": "nurse 1", "incident_id": "abc123",
        "reason": "Bed 04: grimace: brow lowered + eyes squeezed for 15 s. High confidence. PAINAD 7/10 (severe, auto)."}


@pytest.fixture()
def twilio(monkeypatch):
    for k, v in {"twilio_account_sid": "ACtest", "twilio_auth_token": "tok", "twilio_from": "+15550001111",
                 "public_base_url": "https://x.example", "mock_apis": False, "elevenlabs_api_key": ""}.items():
        monkeypatch.setattr(settings, k, v)
    sent = []

    class R:
        status_code = 201

        def json(self):
            return {"sid": "CA1"}

    monkeypatch.setattr(twilio_call.httpx, "post", lambda url, **k: sent.append((url, k)) or R())
    return sent


def test_call_reads_the_alert_and_offers_press_1(twilio):
    r = elevenlabs.outbound_call("+919999999999", VARS)
    assert r["ok"] and r["service"] == "twilio" and len(twilio) == 1
    xml_text = twilio[0][1]["data"]["Twiml"]
    xml.dom.minidom.parseString(xml_text)
    assert "Press 1" in xml_text and "/webhooks/twilio?d=" in xml_text and len(xml_text) < 4000
    said = twilio_call.spoken(VARS)
    assert "15 seconds" in said and "7 out of 10" in said and "auto" not in said and "+" not in said


def test_nothing_is_called_in_mock_mode_or_without_a_full_number(twilio, monkeypatch):
    assert elevenlabs.outbound_call("+91", VARS)["ok"] is False and not twilio
    monkeypatch.setattr(settings, "mock_apis", True)
    assert elevenlabs.outbound_call("+919999999999", VARS)["mock"] is True and not twilio


def test_trial_account_falls_back_and_never_rings_twice(twilio, monkeypatch):
    tried = []

    def post(url, data, **k):
        tried.append(set(data) - {"To", "From"})

        class R:
            status_code = 400 if "Twiml" in data else 201

            def json(self):
                return {"message": "disallowed parameters - trial accounts have limited access"} if "Twiml" in data else {"sid": "CA"}
        return R()

    monkeypatch.setattr(twilio_call.httpx, "post", post)
    assert twilio_call.call("+919999999999", VARS)["message"] == "ringing"
    assert tried == [{"Twiml", "Timeout"}, {"Url"}]


def reencoded(link: str) -> str:
    """What a careless client does to a link: decode it, then encode it its own way."""
    from urllib.parse import parse_qsl, unquote, urlsplit

    u = urlsplit(link.removeprefix("https://x.example"))
    return u.path + "?" + "&".join(f"{k}={v}" for k, v in parse_qsl(unquote(u.query)))


@pytest.fixture()
def alerting(client, monkeypatch):  # noqa: F811
    import time

    c, S = client
    monkeypatch.setattr(settings, "twilio_auth_token", "tok")
    monkeypatch.setattr(settings, "public_base_url", "https://x.example")
    b, t = S.ward.beds[settings.live_bed], time.time()
    while b.sm.state != "ALERT":
        S.ward.tick(t)
        t += 1
    return c, b


REAL = ["Bed 04: grimace + restless for 6 s. Medium confidence. PAINAD 6/10 (moderate, auto)",
        "Bed 04: HR 72\u219296 bpm & 100% \"restless\"; hand on abdomen\n(new)", "\u0bb5\u0bb2\u0bbf"]


@pytest.mark.parametrize("reason", REAL)
def test_the_whole_call_with_real_alert_text(alerting, reason):
    from xml.dom.minidom import parseString

    c, b = alerting
    voice = twilio_call.voice_url({**VARS, "reason": reason, "incident_id": b.sm.incident_id})
    r = c.post(reencoded(voice), data={"CallSid": "CA1"})
    assert r.status_code == 200 and "Press 1" in r.text
    press = reencoded(parseString(r.text).getElementsByTagName("Gather")[0].getAttribute("action"))
    assert "not acknowledged" in c.post(press, data={"Digits": "3"}).text and b.sm.state == "ALERT"
    assert "is acknowledged" in c.post(press, data={"Digits": "1"}).text and b.sm.state == "ACKNOWLEDGED"
    assert "no longer waiting" in c.post(press, data={"Digits": "1"}).text


def test_a_forged_or_changed_link_is_refused(alerting):
    c, b = alerting
    good = twilio_call.voice_url({**VARS, "incident_id": b.sm.incident_id}).removeprefix("https://x.example")
    other = twilio_call.seal("/webhooks/twilio/voice", {**VARS, "bed": "05"})
    for bad in ("/webhooks/twilio/voice", good[:-1] + ("0" if good[-1] != "0" else "1"),
                "/webhooks/twilio/voice?" + other.split("&")[0] + "&" + good.split("&")[1],
                good.replace("/voice?", "?"), good + "x\u00e9"):                # a voice link cannot acknowledge
        assert c.post(bad, data={"Digits": "1"}).status_code == 401, bad
    assert b.sm.state == "ALERT"
