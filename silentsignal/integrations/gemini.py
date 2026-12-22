"""Gemini writes the words: nurse alert line, guardian update (en/ta/hi), shift handover summary.

Gemini NEVER decides whether to alert and NEVER receives images, video or audio: it only gets
the structured JSON built by `event_payload` below. Every call has a 4 s timeout and a
template fallback, so alerts are never delayed or lost if Gemini is slow or down.

SDK: official `google-genai` (client.interactions.create), checked against ai.google.dev docs
on 2026-12-13. Default model gemini-3.5-flash-lite (stable, low latency; gemini-2.5-flash is
deprecated and now routes there).
"""
from __future__ import annotations

import json
import logging
import statistics
import time

from silentsignal.config import settings
from silentsignal.integrations import mocks

log = logging.getLogger(__name__)

TIMEOUT_S = 4.0
LANGS = {"en": "English", "ta": "Tamil", "hi": "Hindi"}

SYSTEM = (
    "You write short messages for a hospital bedside monitoring system that watches non-verbal "
    "patients for signs of discomfort. You are given structured JSON only. Rules: never diagnose; "
    "never guess the cause of discomfort; never recommend or mention medication, doses or "
    "treatment; never invent signals or numbers that are not in the JSON; do not use the "
    "patient's name. Output plain text only, no markdown."
)

ALLOWED = ("bed", "level", "confidence", "score", "reasons", "headline", "duration_s", "state", "scale", "care_hint",
           "minutes_since_alert", "contacted", "message", "eased_after_min", "acknowledged_by", "t")


def event_payload(ev: dict) -> dict:
    """Whitelist of fields that may be sent to Gemini (numbers and tags only)."""
    out = {k: ev[k] for k in ALLOWED if k in ev and ev[k] is not None}
    if "t" in out:
        out["time"] = time.strftime("%H:%M", time.localtime(out.pop("t")))
    return out


# ---------------- template fallbacks ----------------
def _short(tags: list[str]) -> str:
    return " + ".join(tags[:4]) if tags else "signs of discomfort"


def template_nurse(ev: dict) -> str:
    dur = ev.get("duration_s")
    dur_s = f" for {int(dur)} s" if dur else ""
    conf = (ev.get("confidence") or "low").capitalize()
    scale = f" {ev['scale']}." if ev.get("scale") else ""
    hint = f" Ward notes: {ev['care_hint']}." if ev.get("care_hint") else ""
    return f"Bed {ev.get('bed', '?')}: {_short(ev.get('reasons', []))}{dur_s}. {conf} confidence.{scale}{hint}"


GUARDIAN_TEMPLATES = {
    "alert": {
        "en": "An update from the ward: the bedside monitor for bed {bed} noticed signs of discomfort, and the nurses "
              "have been informed. The care team is looking after your family member. We will update you again soon.",
        "ta": "வார்டிலிருந்து ஒரு தகவல்: படுக்கை {bed} இல் உள்ள உங்கள் குடும்ப உறுப்பினருக்கு அசௌகரியத்தின் அறிகுறிகள் "
              "தென்பட்டன. செவிலியர்களுக்குத் தெரிவிக்கப்பட்டுள்ளது, பராமரிப்புக் குழு கவனித்து வருகிறது. "
              "விரைவில் மீண்டும் தகவல் தருவோம்.",
        "hi": "वार्ड से एक जानकारी: बेड {bed} पर आपके परिजन में बेचैनी के संकेत दिखे हैं, और नर्सों को सूचित कर दिया "
              "गया है। देखभाल टीम उनका ध्यान रख रही है। हम जल्द ही आपको फिर से जानकारी देंगे।",
    },
    "recovered": {
        "en": "Good news from the ward: your family member in bed {bed} is more comfortable now. "
              "The care team continues to look after them.",
        "ta": "வார்டிலிருந்து நல்ல செய்தி: படுக்கை {bed} இல் உள்ள உங்கள் குடும்ப உறுப்பினர் இப்போது "
              "அமைதியாக உள்ளார். பராமரிப்புக் குழு தொடர்ந்து கவனித்து வருகிறது.",
        "hi": "वार्ड से अच्छी खबर: बेड {bed} पर आपके परिजन अब पहले से आराम में हैं। "
              "देखभाल टीम लगातार उनका ध्यान रख रही है।",
    },
}


def template_guardian(ev: dict, language: str) -> str:
    kind = "recovered" if ev.get("type") == "recovered" else "alert"
    lang = language if language in LANGS else "en"
    return GUARDIAN_TEMPLATES[kind][lang].format(bed=ev.get("bed", "?"))


def template_summary(events: list[dict], care: dict | None = None) -> str:
    alerts = [e for e in events if e.get("type") == "alert"]
    acks = [e for e in events if e.get("type") == "acknowledged"]
    eased = [e for e in events if e.get("type") == "recovered"]
    beds = sorted({e.get("bed") for e in alerts})
    lines = [f"Shift summary: {len(alerts)} alert(s) on {len(beds)} bed(s)" + (f" ({', '.join(beds)})." if beds else ".")]
    rts = [e.get("response_s") for e in acks if e.get("response_s") is not None]
    if rts:
        lines.append(f"{len(acks)} acknowledged; median response {statistics.median(rts) / 60:.1f} min.")
    for e in alerts[-5:]:
        lines.append(f"- Bed {e.get('bed')} at {time.strftime('%H:%M', time.localtime(e['t']))}: "
                     f"{_short(e.get('reasons', []))}.")
    if eased:
        lines.append(f"Pain eased after care in {len(eased)} case(s).")
    still = [e for e in events if e.get("type") == "still_high"]
    if still:
        lines.append(f"Still high after care (re-alerted): {len(still)}.")
    helped = [d for d in (care or {}).get("what_helped", []) if d.get("eased")]
    if helped:
        lines.append(f"Bed {care.get('bed')}, what has helped (ward notes): " + "; ".join(
            f"{d['label']} {d['eased']}/{d['used']}" for d in helped[:4]) + ".")
    return "\n".join(lines)


# ---------------- Gemini calls ----------------
class GeminiWriter:
    def __init__(self):
        self._client = None
        self.model = settings.gemini_model or "gemini-3.5-flash-lite"

    @property
    def live(self) -> bool:
        return not settings.mock_apis and bool(settings.gemini_api_key)

    def _generate(self, prompt: str, payload: dict | list) -> str | None:
        data = json.dumps(payload, ensure_ascii=False, default=str)
        if not self.live:
            mocks.record("gemini", "generate", prompt=prompt[:60])
            return None
        try:
            if self._client is None:
                from google import genai

                self._client = genai.Client(api_key=settings.gemini_api_key)
            t0 = time.time()
            r = self._client.interactions.create(model=self.model, system_instruction=SYSTEM,
                                                 input=f"{prompt}\n\nJSON:\n{data}", timeout=TIMEOUT_S)
            text = (getattr(r, "output_text", None) or "").strip()
            log.info("gemini %s in %.2fs", self.model, time.time() - t0)
            return text or None
        except Exception as e:  # timeout, quota, network: fall back to the template
            log.warning("gemini failed (%s): using template", type(e).__name__)
            return None

    def nurse_reason(self, ev: dict) -> tuple[str, str]:
        p = event_payload(ev)
        text = self._generate(
            "Write ONE clinical line (max 25 words) for the nurse, in this style: "
            "'Bed 04: grimace + groaning + restless for 45 s, HR up 24 bpm. High confidence.' "
            "Use only the signals in `reasons`, the duration and the confidence; if `scale` is present, "
            "end with it exactly as given (it is an automatic estimate).", p)
        return (text, "gemini") if text else (template_nurse(ev), "template")

    def guardian_update(self, ev: dict, language: str) -> tuple[str, str]:
        lang = language if language in LANGS else "en"
        p = event_payload(ev)
        kind = "the patient has become more comfortable again" if ev.get("type") == "recovered" \
            else "the monitor noticed signs of discomfort and the nurses have been informed"
        text = self._generate(
            f"Write 2-3 calm, plain sentences in {LANGS[lang]} for a family member. Tell them that {kind}. "
            "Reassure without promising outcomes. No diagnosis, no medical advice, no medication, no numbers "
            "except the bed number.", p)
        return (text, "gemini") if text else (template_guardian(ev, lang), "template")

    def shift_summary(self, events: list[dict], care: dict | None = None) -> tuple[str, str]:
        slim = [event_payload(e) | {"type": e.get("type"), "response_s": e.get("response_s")} for e in events]
        payload = {"events": slim[-200:], "care_notes": care or {}}
        text = self._generate(
            "Write a short shift handover summary for the incoming nurse (max 130 words): number of alerts per "
            "bed, what signals triggered them, how quickly they were acknowledged, whether discomfort eased "
            "after care, which recorded nursing actions were followed by easing (state these as counts from the "
            "ward's notes, never as advice), and any bed still needing attention. Facts from the JSON only.", payload)
        return (text, "gemini") if text else (template_summary(events, care), "template")
