"""Telegram backup channel: alert text with an inline "Acknowledge" button, guardian voice notes.

Uses the Bot API over HTTPS with long polling (getUpdates) for button presses, so it works
without a public webhook URL. Pressing the button calls on_ack(bed, by).
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

import httpx

from silentsignal.config import settings
from silentsignal.integrations import mocks

log = logging.getLogger(__name__)


def _live() -> bool:
    return not settings.mock_apis and bool(settings.telegram_bot_token and settings.telegram_chat_id)


def _url(method: str) -> str:
    return f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}"


def send_alert(text: str, bed: str, incident_id: str | None = None) -> dict:
    if not _live():
        return mocks.record("telegram", "send_alert", bed=bed, text=text)
    body = {"chat_id": settings.telegram_chat_id, "text": text}
    if incident_id:
        body["reply_markup"] = {"inline_keyboard": [[{"text": f"✅ Acknowledge bed {bed}",
                                                       "callback_data": f"ack:{bed}:{incident_id}"}]]}
    return _post("sendMessage", json=body)


def send_text(text: str, chat_id: str | None = None) -> dict:
    if not _live():
        return mocks.record("telegram", "send_text", text=text)
    return _post("sendMessage", json={"chat_id": chat_id or settings.telegram_chat_id, "text": text})


def send_voice(path: Path | None, caption: str, chat_id: str | None = None) -> dict:
    """Voice note (mp3 is accepted by sendVoice). Without audio, sends the caption as text."""
    if not _live():
        return mocks.record("telegram", "send_voice", caption=caption, has_audio=bool(path))
    if not path:
        return send_text(caption, chat_id)
    with open(path, "rb") as f:
        return _post("sendVoice", data={"chat_id": chat_id or settings.telegram_chat_id, "caption": caption[:1000]},
                     files={"voice": (path.name, f, "audio/mpeg")})


def send_animation(path: Path, caption: str, chat_id: str | None = None) -> dict:
    """GIF clip (the landmark-only evidence replay) to the care-team chat."""
    if not _live():
        return mocks.record("telegram", "send_animation", caption=caption, file=path.name)
    with open(path, "rb") as f:
        return _post("sendAnimation", data={"chat_id": chat_id or settings.telegram_chat_id, "caption": caption[:1000]},
                     files={"animation": (path.name, f, "image/gif")})


def _post(method: str, **kw) -> dict:
    try:
        r = httpx.post(_url(method), timeout=15, **kw)
        ok = r.status_code == 200 and r.json().get("ok", False)
        if not ok:
            log.error("telegram %s failed: %s %s", method, r.status_code, r.text[:200])
        return {"service": "telegram", "action": method, "ok": ok}
    except Exception as e:
        log.error("telegram %s failed: %s", method, e)
        return {"service": "telegram", "action": method, "ok": False, "error": str(e)}


class AckPoller:
    """Background long-poll for inline-button presses."""

    def __init__(self, on_ack: Callable[[str, str, str], bool]):
        self.on_ack = on_ack
        self._stop = threading.Event()
        self._offset = 0

    def start(self) -> "AckPoller":
        if _live():
            threading.Thread(target=self._run, name="telegram-poll", daemon=True).start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        with httpx.Client(timeout=35) as client:
            while not self._stop.is_set():
                try:
                    r = client.get(_url("getUpdates"), params={"timeout": 25, "offset": self._offset,
                                                               "allowed_updates": '["callback_query"]'})
                    for upd in r.json().get("result", []):
                        self._offset = upd["update_id"] + 1
                        cq = upd.get("callback_query")
                        if not cq or not str(cq.get("data", "")).startswith("ack:"):
                            continue
                        chat = str(((cq.get("message") or {}).get("chat") or {}).get("id", ""))
                        if chat != str(settings.telegram_chat_id):
                            continue  # only the configured care-team chat can acknowledge
                        _, bed, incident_id = (str(cq["data"]).split(":", 2) + [""])[:3]
                        who = (cq.get("from") or {}).get("first_name") or "telegram user"
                        done = bool(incident_id and self.on_ack(bed, who, incident_id))
                        client.post(_url("answerCallbackQuery"), json={
                            "callback_query_id": cq["id"],
                            "text": f"Bed {bed} acknowledged" if done else f"Bed {bed}: nothing to acknowledge"})
                except Exception as e:
                    log.warning("telegram poll error: %s", e)
                    self._stop.wait(3)
