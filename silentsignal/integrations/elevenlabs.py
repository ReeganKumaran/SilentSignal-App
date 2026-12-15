"""ElevenLabs: outbound phone calls via the Agents + Twilio integration, and multilingual TTS.

Endpoints checked against elevenlabs.io/docs on 2026-12-13:
  POST /v1/convai/twilio/outbound-call  {agent_id, agent_phone_number_id, to_number,
        conversation_initiation_client_data: {dynamic_variables: {...}}}
        -> {success, message, conversation_id, callSid}
  POST /v1/text-to-speech/{voice_id}?output_format=mp3_44100_128  {text, model_id}
        eleven_multilingual_v2 supports en, hi and ta.
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
from pathlib import Path

import httpx

from silentsignal.config import settings
from silentsignal.integrations import mocks, twilio_call

log = logging.getLogger(__name__)

API = "https://api.elevenlabs.io"
TTS_MODEL = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_multilingual_v2")


def _live() -> bool:
    return not settings.mock_apis and bool(settings.elevenlabs_api_key)


def _headers() -> dict:
    return {"xi-api-key": settings.elevenlabs_api_key, "Content-Type": "application/json"}


def outbound_call(to_number: str, dynamic_vars: dict) -> dict:
    """Ring a nurse/guardian; the agent reads the alert and waits for 'acknowledged'."""
    dv = {k: str(v) for k, v in dynamic_vars.items()}
    agent_ready = settings.elevenlabs_api_key and settings.elevenlabs_agent_id and settings.elevenlabs_phone_number_id
    if not settings.mock_apis and not agent_ready and twilio_call.configured():
        return twilio_call.call(to_number, dv)
    if not _live() or not to_number:
        why = "mock" if settings.mock_apis else ("no phone number" if not to_number else "no API key")
        return mocks.record("elevenlabs", "outbound_call", to=_mask(to_number), vars=dv, why=why)
    body = {
        "agent_id": settings.elevenlabs_agent_id,
        "agent_phone_number_id": settings.elevenlabs_phone_number_id,
        "to_number": to_number,
        "conversation_initiation_client_data": {"dynamic_variables": dv},
    }
    try:
        r = httpx.post(f"{API}/v1/convai/twilio/outbound-call", json=body, headers=_headers(), timeout=15)
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"text": r.text}
        ok = r.status_code == 200 and data.get("success", False)
        log.info("outbound call to %s: %s %s", _mask(to_number), r.status_code, data.get("message"))
        return {"service": "elevenlabs", "action": "outbound_call", "ok": ok, "status": r.status_code,
                "conversation_id": data.get("conversation_id"), "call_sid": data.get("callSid"),
                "message": data.get("message") or data.get("detail")}
    except Exception as e:
        log.error("outbound call failed: %s", e)
        return {"service": "elevenlabs", "action": "outbound_call", "ok": False, "error": str(e)}


def tts(text: str, language: str = "en") -> Path | None:
    """Text -> mp3 in data/audio (cached by text, so a demo can run on pre-generated audio)."""
    settings.audio_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{settings.elevenlabs_voice_id}|{TTS_MODEL}|{text}".encode()).hexdigest()[:16]
    path = settings.audio_dir / f"{language}_{key}.mp3"
    if path.exists():
        return path
    if not _live() or not settings.elevenlabs_voice_id:
        mocks.record("elevenlabs", "tts", language=language, chars=len(text))
        return None
    try:
        r = httpx.post(f"{API}/v1/text-to-speech/{settings.elevenlabs_voice_id}",
                       params={"output_format": "mp3_44100_128"},
                       json={"text": text, "model_id": TTS_MODEL}, headers=_headers(), timeout=20)
        if r.status_code != 200:
            log.error("tts failed: %s %s", r.status_code, r.text[:200])
            return None
        path.write_bytes(r.content)
        return path
    except Exception as e:
        log.error("tts failed: %s", e)
        return None


def play(path: Path | None, fallback_text: str = "") -> None:
    """Play on the laptop speaker without blocking. Falls back to the macOS `say` voice offline."""
    try:
        if path and shutil.which("afplay"):
            subprocess.Popen(["afplay", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif path and shutil.which("ffplay"):
            subprocess.Popen(["ffplay", "-nodisp", "-autoexit", str(path)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        elif fallback_text and shutil.which("say") and os.getenv("SPEAK_FALLBACK", "1") == "1":
            subprocess.Popen(["say", fallback_text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log.warning("audio playback failed: %s", e)


def _mask(num: str) -> str:
    return (num[:3] + "…" + num[-2:]) if num and len(num) > 6 else (num or "")
