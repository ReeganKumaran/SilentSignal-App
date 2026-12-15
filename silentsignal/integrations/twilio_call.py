"""Phone calls placed directly through Twilio: rings the nurse, reads the alert, "press 1" acknowledges it.

Used when the Twilio values are set and the ElevenLabs agent is not. Needs no ElevenLabs account.

    python -m silentsignal.integrations.twilio_call --set-token     type the auth token (hidden) into .env
    python -m silentsignal.integrations.twilio_call --check         is the account ready? (places no call)
    python -m silentsignal.integrations.twilio_call --test nurse_1  place one real test call
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import logging
import re
import time
from urllib.parse import parse_qsl, urlencode
from xml.sax.saxutils import escape

import httpx

from silentsignal.config import ROOT, settings

log = logging.getLogger(__name__)
API = "https://api.twilio.com/2010-04-01/Accounts"
E164 = re.compile(r"^\+[1-9]\d{9,14}$")
SAY = '<Say language="en-IN">{}</Say>'
TRIAL_URL = "https://webhooks.twilio.com/v1/Voice/Template/voice_text_to_speech"
HELP = {  # Twilio error code -> what to do about it
    20003: "the account SID or auth token is wrong",
    21210: "TWILIO_TRIAL_FROM is not a number of this Twilio account",
    21215: "calls to this country are switched off: Twilio console > Voice > Settings > Geo permissions > India",
    21219: "a trial account can only call verified numbers: add this number under Verified Caller IDs",
}


def configured() -> bool:
    return bool(settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from)


def spoken(vars_: dict) -> str:
    """The alert as a sentence that sounds right when read aloud."""
    reason = re.sub(r"\([^)]*\)", "", vars_.get("reason", ""))            # "(severe, auto, ...)"
    reason = re.sub(r"^Bed \w+:\s*", "", reason).replace(" + ", ", ").replace("/10", " out of 10")
    reason = re.sub(r"(\d+) s\b", r"\1 seconds", reason)
    reason = re.sub(r"\s+", " ", reason).replace(" .", ".").strip().rstrip(".")
    bed = " ".join(str(vars_.get("bed", "")))
    return f"This is Silent Signal, calling from the ward. Bed {bed} needs a check. {reason}."


def seal(path: str, params: dict) -> str:
    """Query string with a secret code over its values. Only this server can make one, so only a link that we gave
    to Twilio for this very call is accepted. (On trial accounts Twilio's own signature did not verify.)"""
    q = {k: str(v) for k, v in sorted(params.items())}
    code = hmac.new(settings.twilio_auth_token.encode(), (path + urlencode(q)).encode(), hashlib.sha256).hexdigest()[:32]
    return urlencode({**q, "key": code})


def sealed(path: str, params: dict) -> bool:
    q = dict(params)
    given = q.pop("key", "")
    if not (given and settings.twilio_auth_token):
        return False
    return hmac.compare_digest(dict(parse_qsl(seal(path, q), keep_blank_values=True))["key"], given)


def twiml(vars_: dict) -> str:
    text = escape(spoken(vars_))
    if not (settings.public_base_url and vars_.get("incident_id")):
        body = SAY.format(text) + '<Pause length="1"/>' + SAY.format(text + " Please acknowledge on the dashboard.")
        return f"<Response>{body}</Response>"
    q = seal("/webhooks/twilio", {"bed": vars_.get("bed", ""), "incident": vars_["incident_id"],
                                  "by": vars_.get("callee", "nurse")})
    action = escape(f"{settings.public_base_url}/webhooks/twilio?{q}", {'"': "&quot;"})
    ask = SAY.format(text + " Press 1 to say you are going to the bed.")
    return (f'<Response><Gather numDigits="1" timeout="8" action="{action}" method="POST">{ask}'
            f'<Pause length="2"/>{ask}</Gather>'
            + SAY.format("No key was pressed. The next person will be called.") + "</Response>")


def voice_url(vars_: dict) -> str:
    """Where Twilio can fetch the spoken alert (/webhooks/twilio/voice, only answered with the code from seal())."""
    keep = {k: str(vars_[k])[:600] for k in ("bed", "incident_id", "callee", "reason") if vars_.get(k)}
    return f"{settings.public_base_url}/webhooks/twilio/voice?{seal('/webhooks/twilio/voice', keep)}"


def attempts(to: str, vars_: dict) -> list[tuple[str, dict]]:
    """Ways to place the call, best first. Trial accounts refuse most parameters, so the later ones ask for less."""
    base = {"To": to, "From": settings.twilio_from}
    out = [("alert", {**base, "Twiml": twiml(vars_), "Timeout": "30"})]
    if settings.public_base_url:
        out.append(("alert", {**base, "Url": voice_url(vars_)}))
    out.append(("ring only", {**base, "Url": TRIAL_URL}))  # Twilio's own sample message: it rings, details are in the app
    return out


def call(to: str, vars_: dict) -> dict:
    out = {"service": "twilio", "action": "outbound_call"}
    if not E164.match(to or ""):
        return {**out, "ok": False, "message": "no valid phone number"}
    for kind, data in attempts(to, vars_):
        try:
            r = httpx.post(f"{API}/{settings.twilio_account_sid}/Calls.json", timeout=15,
                           auth=(settings.twilio_account_sid, settings.twilio_auth_token), data=data)
            d = r.json()
        except Exception as e:  # it may have gone through: never risk ringing twice
            log.error("Twilio call failed: %s", type(e).__name__)
            return {**out, "ok": False, "message": f"could not reach Twilio ({type(e).__name__})"}
        log.info("Twilio (%s, %s): %s %s", kind, "/".join(data), r.status_code, d.get("message", ""))
        if r.status_code == 201 or "trial account" not in str(d.get("message", "")).lower():
            break
    ok = r.status_code == 201
    msg = ("ringing" if kind == "alert" else "ringing (trial account: plays Twilio's sample message)") if ok else \
        HELP.get(d.get("code"), d.get("message", f"HTTP {r.status_code}"))
    log.info("Twilio call to …%s: %s", to[-3:], msg)
    return {**out, "ok": ok, "status": r.status_code, "call_sid": d.get("sid"), "code": d.get("code"), "message": msg}


def wait_result(call_sid: str, timeout_s: float = 90) -> str | None:
    """"answered" or "missed" once Twilio knows, None if it never says."""
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            r = httpx.get(f"{API}/{settings.twilio_account_sid}/Calls/{call_sid}.json", timeout=10,
                          auth=(settings.twilio_account_sid, settings.twilio_auth_token))
            st = r.json().get("status")
        except Exception:
            st = None
        if st in ("in-progress", "completed"):
            return "answered"
        if st in ("no-answer", "busy", "failed", "canceled"):
            return "missed"
        time.sleep(2)
    return None


def signature(url: str, params: dict, token: str) -> str:
    """Twilio's request signature: HMAC-SHA1 over the full URL followed by the sorted form fields."""
    data = url + "".join(k + str(params[k]) for k in sorted(params))
    return base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def genuine(path_and_query: str, params: dict, given: str | None) -> bool:
    if not (given and settings.twilio_auth_token and settings.public_base_url):
        return False
    want = signature(settings.public_base_url + path_and_query, params, settings.twilio_auth_token)
    return hmac.compare_digest(want, given)


def check() -> list[str]:
    acc = f"{API}/{settings.twilio_account_sid}"
    auth = (settings.twilio_account_sid, settings.twilio_auth_token)
    r = httpx.get(f"{acc}.json", auth=auth, timeout=15)
    if r.status_code != 200:
        return [f"login failed: {HELP.get(r.json().get('code'), r.status_code)}"]
    a = r.json()
    lines = [f"login ok: {a.get('type')} account, {a.get('status')}"]
    nums = [n["phone_number"] for n in httpx.get(f"{acc}/IncomingPhoneNumbers.json", auth=auth, timeout=15).json()
            .get("incoming_phone_numbers", [])]
    if a.get("type") == "Trial" and not nums:  # shared trial number: Twilio's lists stay empty, so only a call can tell
        return [*lines, "trial number: only numbers you verified with Twilio can be called"]
    lines.append(f"calling from {settings.twilio_from}: {'ok' if settings.twilio_from in nums else 'NOT in this account'}")
    ok = {n["phone_number"] for n in httpx.get(f"{acc}/OutgoingCallerIds.json", auth=auth, timeout=15).json()
          .get("outgoing_caller_ids", [])}
    for who, n in (("nurse 1", settings.nurse_1_phone), ("nurse 2", settings.nurse_2_phone)):
        lines.append(f"{who} …{n[-3:]}: {'verified' if n in ok else 'NOT verified (needed on a trial account)'}")
    return lines


def set_token() -> None:
    import getpass

    t = getpass.getpass("Twilio auth token (hidden): ").strip()
    if not re.fullmatch(r"[0-9a-f]{32}", t):
        raise SystemExit("that does not look like an auth token (32 characters, 0-9 and a-f); nothing was saved")
    p = ROOT / ".env"
    lines = [x for x in p.read_text().splitlines() if not x.startswith("TWILIO_AUTH_TOKEN=")]
    p.write_text("\n".join([*lines, f"TWILIO_AUTH_TOKEN={t}"]) + "\n")
    print("saved to .env")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set-token", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--test", choices=["nurse_1", "nurse_2"])
    a = ap.parse_args()
    if a.set_token:
        return set_token()
    if not configured():
        raise SystemExit("TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN or TWILIO_TRIAL_FROM is empty in .env")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if a.check:
        print("\n".join(check()))
    if a.test:
        print(call(getattr(settings, f"{a.test}_phone"), {"bed": "04", "callee": a.test.replace("_", " "),
                                                         "reason": "This is only a test call. Nobody needs help."}))


if __name__ == "__main__":
    main()
