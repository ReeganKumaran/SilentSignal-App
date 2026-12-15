import xml.dom.minidom
from urllib.parse import urlencode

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
    assert "Press 1" in xml_text and "incident=abc123" in xml_text and len(xml_text) < 4000
    said = twilio_call.spoken(VARS)
    assert "15 seconds" in said and "7 out of 10" in said and "auto" not in said and "+" not in said


def test_nothing_is_called_in_mock_mode_or_without_a_full_number(twilio, monkeypatch):
    assert elevenlabs.outbound_call("+91", VARS)["ok"] is False and not twilio
    monkeypatch.setattr(settings, "mock_apis", True)
    assert elevenlabs.outbound_call("+919999999999", VARS)["mock"] is True and not twilio


def test_only_a_signed_key_press_acknowledges(client, monkeypatch):  # noqa: F811
    import time

    c, S = client
    monkeypatch.setattr(settings, "twilio_auth_token", "tok")
    monkeypatch.setattr(settings, "public_base_url", "https://x.example")
    bed, t = settings.live_bed, time.time()
    b = S.ward.beds[bed]
    while b.sm.state != "ALERT":
        S.ward.tick(t)
        t += 1
    path = "/webhooks/twilio?" + urlencode({"bed": bed, "incident": b.sm.incident_id, "by": "nurse 1"})

    def press(digit, sig=None):
        form = {"Digits": digit, "CallSid": "CA1"}
        h = {"x-twilio-signature": sig or twilio_call.signature("https://x.example" + path, form, "tok")}
        return c.post(path, data=form, headers=h)

    assert press("1", "forged").status_code == 401 and b.sm.state == "ALERT"
    assert "not acknowledged" in press("5").text and b.sm.state == "ALERT"
    assert "is acknowledged" in press("1").text and b.sm.state == "ACKNOWLEDGED"
    assert "no longer waiting" in press("1").text


def test_signature_matches_twilios_documented_example():
    params = {"CallSid": "CA1234567890ABCDE", "Caller": "+14158675309", "Digits": "1234", "From": "+14158675309",
              "To": "+18005551212"}
    assert twilio_call.signature("https://mycompany.com/myapp.php?foo=1&bar=2", params, "12345") == \
        "RSOYDt4T1cUTdK1PDd93/VVr8B8="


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


def test_voice_message_is_only_given_to_twilio(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(settings, "twilio_auth_token", "tok")
    monkeypatch.setattr(settings, "public_base_url", "https://x.example")
    url = twilio_call.voice_url(VARS)
    path = url.removeprefix("https://x.example")
    assert c.post(path[:-1] + ("0" if path[-1] != "0" else "1"), data={"CallSid": "CA1"}).status_code == 401
    assert c.post(path.replace("bed=04", "bed=05")).status_code == 401             # a changed link is refused
    assert c.get(path + "&CallSid=CA1").status_code == 200                         # Twilio may add its own values
    r = c.post(path, data={"CallSid": "CA1"})                                      # no usable signature: trial account
    assert r.status_code == 200 and "Press 1" in r.text
    r = c.post(path, data={"CallSid": "CA1"}, headers={"x-twilio-signature":
                                                        twilio_call.signature(url, {"CallSid": "CA1"}, "tok")})
    assert r.status_code == 200 and "brow lowered" in r.text and "Press 1" in r.text


def test_press_1_works_from_the_link_inside_the_call(client, monkeypatch):  # noqa: F811
    import time
    from xml.dom.minidom import parseString

    c, S = client
    monkeypatch.setattr(settings, "twilio_auth_token", "tok")
    monkeypatch.setattr(settings, "public_base_url", "https://x.example")
    bed, t = settings.live_bed, time.time()
    b = S.ward.beds[bed]
    while b.sm.state != "ALERT":
        S.ward.tick(t)
        t += 1
    voice = twilio_call.voice_url({**VARS, "incident_id": b.sm.incident_id}).removeprefix("https://x.example")
    said = parseString(c.post(voice, data={"CallSid": "CA1"}).text)
    action = said.getElementsByTagName("Gather")[0].getAttribute("action").removeprefix("https://x.example")
    assert "not acknowledged" in c.post(action, data={"Digits": "3"}).text and b.sm.state == "ALERT"
    assert "is acknowledged" in c.post(action, data={"Digits": "1"}).text and b.sm.state == "ACKNOWLEDGED"
    assert b.sm.last_result is not None
