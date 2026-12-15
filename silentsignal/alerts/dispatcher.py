"""Turns state-machine events into actions: Gemini text, spoken alert, Telegram, phone calls.

Runs on one background worker so the 1 Hz loop never waits on the network, while events are
still handled in order (the nurse line is written before Nurse 1's call uses it).
Every action is reported through `on_action` so it is logged and shown on the timeline.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable

from silentsignal.alerts.escalation import contact_for
from silentsignal.config import settings
from silentsignal.integrations import elevenlabs, telegram
from silentsignal.integrations.gemini import GeminiWriter

log = logging.getLogger(__name__)

LEVEL_WORDS = {"strong_pain": "strong pain", "discomfort": "discomfort", "watch": "watch", "calm": "calm"}


class Dispatcher:
    def __init__(self, on_action: Callable[[str, dict], None] | None = None, speak: bool = True,
                 is_alert_active: Callable[[str, str], bool] | None = None,
                 on_call: Callable[[str, str, str, str], None] | None = None):
        self.on_call = on_call  # (bed, incident, person, "answered" | "missed") for real phone calls
        self.is_alert_active = is_alert_active
        self.gemini = GeminiWriter()
        self.on_action = on_action or (lambda bed, a: None)
        self.speak = speak
        self.nurse_text: dict[str, str] = {}
        self.guardian_contacted: dict[str, bool] = {}
        self._q: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="dispatcher", daemon=True)
        self._thread.start()

    # ---------- public ----------
    def handle(self, ev: dict) -> None:
        if ev["type"] in ("alert", "escalate", "acknowledged", "recovered"):
            self._q.put(ev)

    def flush(self, timeout: float = 10.0) -> None:
        """Wait until queued events are handled (tests)."""
        end = time.time() + timeout
        while not self._q.empty() and time.time() < end:
            time.sleep(0.02)
        self._q.join()

    def evidence(self, ev: dict, signals: list[dict], trace: list[dict] | None) -> None:
        """Render the landmark-only replay on its own thread, so it never delays the nurse's call."""
        threading.Thread(target=self._evidence, args=(ev, signals, trace), name="evidence", daemon=True).start()

    def _evidence(self, ev: dict, signals: list[dict], trace: list[dict] | None) -> None:
        from silentsignal.alerts import evidence as ev_mod

        bed = ev["bed"]
        try:
            path = ev_mod.render_clip(bed, ev["t"], ev.get("headline", ""), signals, trace)
        except Exception:
            log.exception("evidence replay failed")
            return
        if not path:
            return
        self._emit(bed, service="silentsignal", action="evidence_replay", ok=True, url=f"/api/evidence/{path.name}",
                   landmarks=bool(trace))
        r = telegram.send_animation(path, f"Bed {bed}: the {ev_mod.CLIP_S} s before the alert "
                                          "(landmark dots and signal levels only, no video)")
        self._emit(bed, service="telegram", action="evidence_sent", ok=r.get("ok", r.get("mock", False)),
                   mock=r.get("mock", False))
        ev_mod.cleanup()

    def shift_summary(self, events: list[dict], care: dict | None = None) -> dict:
        text, src = self.gemini.shift_summary(events, care)
        return {"text": text, "source": src}

    # ---------- worker ----------
    def _run(self) -> None:
        while True:
            ev = self._q.get()
            try:
                getattr(self, f"_on_{ev['type']}")(ev)
            except Exception:
                log.exception("dispatch failed for %s", ev.get("type"))
            finally:
                self._q.task_done()

    def _emit(self, bed: str, **action) -> None:
        action.setdefault("t", time.time())
        self.on_action(bed, action)

    def _on_alert(self, ev: dict) -> None:
        bed = ev["bed"]
        self.guardian_contacted[bed] = False
        text, src = self.gemini.nurse_reason(ev)
        self.nurse_text[bed] = text
        self._emit(bed, service="gemini" if src == "gemini" else "template", action="nurse_reason", ok=True, text=text)
        if self.speak:
            spoken = f"Attention. {text}"
            path = elevenlabs.tts(spoken, "en")
            elevenlabs.play(path, fallback_text=spoken)
            self._emit(bed, service="elevenlabs", action="spoken_alert", ok=True, audio=bool(path))
        r = telegram.send_alert(f"🔴 SilentSignal alert\n{text}\n{ev.get('headline', '')}", bed, ev.get("incident_id"))
        self._emit(bed, service="telegram", action="alert_message", ok=r.get("ok", r.get("mock", False)),
                   mock=r.get("mock", False))

    def _on_escalate(self, ev: dict) -> None:
        bed, target = ev["bed"], ev["target"]
        incident_id = ev.get("incident_id")
        if self.is_alert_active is not None and not self.is_alert_active(bed, incident_id):
            return
        reason = self.nurse_text.get(bed) or ", ".join(ev.get("reasons", [])[:3])
        dur = ev.get("duration_s") or int(time.time() - ev["t"]) or settings.alert_sustain_s
        vars_ = {"bed": bed, "reason": reason, "level": LEVEL_WORDS.get(ev.get("level"), ev.get("level") or ""),
                 "duration": f"{int(dur)} seconds", "confidence": ev.get("confidence") or "",
                 "callee": target.replace("_", " "), "incident_id": incident_id or ""}
        r = elevenlabs.outbound_call(contact_for(target), vars_)
        self._emit(bed, service=r.get("service", "elevenlabs"), action=f"call_{target}", ok=r.get("ok", r.get("mock", False)),
                   mock=r.get("mock", False), conversation_id=r.get("conversation_id"), incident_id=incident_id,
                   message=r.get("message") or r.get("why"))
        if self.on_call is not None and not r.get("mock"):
            if r.get("service") == "twilio" and r.get("ok") and r.get("call_sid"):
                threading.Thread(target=self._follow_call, args=(bed, incident_id, target, r["call_sid"]),
                                 name="follow-call", daemon=True).start()
            elif not r.get("ok"):
                self.on_call(bed, incident_id, target, "missed")  # the call could not even be placed
        if target == "guardian":
            self.guardian_contacted[bed] = True
            self._guardian_note(ev)

    def _follow_call(self, bed: str, incident_id: str, target: str, call_sid: str) -> None:
        from silentsignal.integrations import twilio_call

        result = twilio_call.wait_result(call_sid)
        if result:
            self.on_call(bed, incident_id, target, result)

    def _guardian_note(self, ev: dict) -> None:
        bed, lang = ev["bed"], settings.guardian_language
        text, src = self.gemini.guardian_update(ev, lang)
        path = elevenlabs.tts(text, lang)
        r = telegram.send_voice(path, text, chat_id=settings.guardian_telegram_chat_id or None)
        self._emit(bed, service="gemini" if src == "gemini" else "template", action=f"guardian_update_{lang}",
                   ok=True, text=text)
        self._emit(bed, service="telegram", action="guardian_voice_note", ok=r.get("ok", r.get("mock", False)),
                   mock=r.get("mock", False), audio=bool(path))

    def _on_acknowledged(self, ev: dict) -> None:
        rs = ev.get("response_s")
        msg = f"✅ Bed {ev['bed']} acknowledged by {ev.get('by')} via {ev.get('channel')}" + \
              (f" after {rs:.0f} s" if rs is not None else "")
        r = telegram.send_text(msg)
        self._emit(ev["bed"], service="telegram", action="ack_message", ok=r.get("ok", r.get("mock", False)),
                   mock=r.get("mock", False))

    def _on_recovered(self, ev: dict) -> None:
        r = telegram.send_text(f"🟢 Bed {ev['bed']}: {ev.get('message', 'pain eased')}")
        self._emit(ev["bed"], service="telegram", action="recovery_message", ok=r.get("ok", r.get("mock", False)),
                   mock=r.get("mock", False))
        if self.guardian_contacted.get(ev["bed"]):
            self._guardian_note(ev)
