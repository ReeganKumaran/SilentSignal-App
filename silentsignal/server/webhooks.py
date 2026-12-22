"""Webhooks reached through the public tunnel (PUBLIC_BASE_URL):

* POST /webhooks/ack       ElevenLabs agent tool body: {"bed": "04", "incident_id": "<alert id>"},
                            header x-silentsignal-token: <WEBHOOK_SECRET>
* POST /webhooks/telegram  Telegram webhook mode (optional; long polling is used by default),
                            header X-Telegram-Bot-Api-Secret-Token: <WEBHOOK_SECRET>
"""
from __future__ import annotations

import hmac
import logging
from urllib.parse import parse_qsl

from fastapi import APIRouter, Header, HTTPException, Request, Response

from silentsignal.config import settings
from silentsignal.integrations import twilio_call

log = logging.getLogger(__name__)


def _check(token: str | None) -> None:
    secret = settings.webhook_secret
    if not secret:
        if settings.mock_apis:
            return  # local demo without a secret
        raise HTTPException(503, "WEBHOOK_SECRET is not set")
    if not token or not hmac.compare_digest(token, secret):
        raise HTTPException(401, "bad token")


def make_router(get_ward) -> APIRouter:
    r = APIRouter()

    @r.post("/webhooks/ack")
    async def ack(request: Request, x_silentsignal_token: str | None = Header(default=None)):
        _check(x_silentsignal_token)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        bed = str(body.get("bed") or settings.live_bed).strip()
        bed = bed.zfill(2) if bed.isdigit() else bed
        who = str(body.get("by") or body.get("callee") or "nurse (phone)")
        incident_id = body.get("incident_id")
        ok = bool(isinstance(incident_id, str) and incident_id and
                  get_ward().acknowledge(bed, by=who, channel="phone", incident_id=incident_id))
        log.info("phone ack for bed %s: %s", bed, ok)
        return {"ok": ok, "bed": bed, "message": "Alert acknowledged. Thank you." if ok else "No active alert for this bed."}

    async def from_twilio(request: Request) -> tuple[dict, dict]:
        """(values in our link, values Twilio sent). Refuses anything but a link made by this server."""
        raw = await request.body()
        form = dict(parse_qsl(raw[:20000].decode("utf-8", "replace"), keep_blank_values=True))
        query = dict(request.query_params)
        path = request.url.path
        ours = twilio_call.unseal(path, query)
        log.info("Twilio request %s %s: link %s", request.method, path, "ok" if ours is not None else "REFUSED")
        if ours is None:
            raise HTTPException(401, "not a link from this server")
        return ours, {**query, **form}

    @r.api_route("/webhooks/twilio/voice", methods=["GET", "POST"])
    async def twilio_voice(request: Request):
        """Twilio asks what to say when the nurse picks up."""
        ours, _ = await from_twilio(request)
        return Response(twilio_call.twiml(ours), media_type="text/xml")

    @r.api_route("/webhooks/twilio", methods=["GET", "POST"])
    async def twilio(request: Request):
        """The nurse pressed a key during the call (see integrations/twilio_call.py)."""
        ours, sent = await from_twilio(request)
        pressed, incident = sent.get("Digits"), ours.get("incident", "")
        ok = pressed == "1" and bool(incident) and get_ward().acknowledge(
            ours.get("bed", ""), by=ours.get("by", "nurse")[:40], channel="phone", incident_id=incident)
        text = ("Thank you. The alert is acknowledged." if ok else
                "This alert is no longer waiting." if pressed == "1" else
                "The alert was not acknowledged. The next person will be called.")
        return Response(f"<Response>{twilio_call.SAY.format(text)}</Response>", media_type="text/xml")

    @r.post("/webhooks/telegram")
    async def telegram(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
        _check(x_telegram_bot_api_secret_token)
        try:
            upd = await request.json()
        except ValueError:
            upd = None
        if not isinstance(upd, dict):
            raise HTTPException(400, "expected a JSON object")
        cq = upd.get("callback_query") or {}
        data = str(cq.get("data", ""))
        chat = str(((cq.get("message") or {}).get("chat") or {}).get("id", ""))
        prefix, bed, incident_id = (data.split(":", 2) + ["", ""])[:3]
        if prefix == "ack" and incident_id and chat == str(settings.telegram_chat_id):
            who = (cq.get("from") or {}).get("first_name") or "telegram user"
            get_ward().acknowledge(bed, by=who, channel="telegram", incident_id=incident_id)
        return {"ok": True}

    return r
