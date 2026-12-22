"""FastAPI server: 1 Hz ward loop, WebSocket /ws, REST API, Pi endpoint, webhooks, dashboard.

    make run   (SIMULATE / MOCK_APIS from .env)
    make sim   (SIMULATE=1 MOCK_APIS=1: no camera, mic, Pi or API keys needed)
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import time
from contextlib import asynccontextmanager
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from silentsignal.config import ROOT, settings
from silentsignal.integrations import telegram
from silentsignal.server.webhooks import make_router
from silentsignal.server.ws import Hub
from silentsignal.storage.db import Store

log = logging.getLogger("silentsignal")
WEB_DIST = ROOT / "web" / "dist"
TUNNEL_HEADERS = ("cf-connecting-ip", "cf-ray", "ngrok-trace-id", "x-forwarded-for")


PUBLIC_DEMO_POSTS = ("/ack", "/phone", "/bedside-check")


def public_demo() -> bool:
    """PUBLIC_DEMO=1 opens the dashboard through the tunnel, but only while every bed is simulated and no real
    call or message can be sent. With a camera, microphone or real APIs in use it has no effect."""
    return settings.public_demo_wanted and settings.simulate and settings.mock_apis


def tunnel_may(method: str, path: str) -> bool:
    if path.startswith("/webhooks/"):
        return True
    return public_demo() and (method == "GET" or (method == "POST" and path.startswith("/api/beds/")
                                                  and path.endswith(PUBLIC_DEMO_POSTS)))


class LocalNetworkOnly:
    """Refuses devices with a public internet address, for pages and WebSockets alike. On a phone hotspot this
    laptop has a public IPv6 address, so "same Wi-Fi only" must be enforced here. The Pi uses its link-local one."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    def allowed(host: str | None, own: str | None = None) -> bool:
        """own = the address of this laptop that was contacted. A public IPv6 address from the same /64 block is a
        neighbour on the same link: on an iPhone hotspot that is the iPhone itself and the devices joined to it."""
        try:
            ip = ipaddress.ip_address(host or "")
        except ValueError:
            return True  # no IP address: an in-process test client
        if not ip.is_global:
            return True
        try:
            here = ipaddress.ip_address(own or "")
        except ValueError:
            return False
        return ip.version == here.version == 6 and int(ip) >> 64 == int(here) >> 64

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and not self.allowed((scope.get("client") or [None])[0],
                                                                       (scope.get("server") or [None])[0]):
            log.warning("refused a connection from outside the local network")
            if scope["type"] == "websocket":
                await receive()
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": "local network only"}, status_code=403)(scope, receive, send)
        await self.app(scope, receive, send)


def listen_sockets(host: str, port: int) -> list[socket.socket]:
    """SERVER_HOST=0.0.0.0 also listens on IPv6: iPhone hotspots often give a Mac no usable IPv4 address."""
    families = [(socket.AF_INET, host)]
    if host in ("0.0.0.0", "") and socket.has_ipv6:
        families = [(socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")]
    elif ":" in host:
        families = [(socket.AF_INET6, host)]
    out = []
    for family, addr in families:
        s = socket.socket(family, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        s.bind((addr, port))
        out.append(s)
    return out


def web_build() -> str | None:
    """Name of the dashboard's current script (it changes with every build), so old tabs can tell they are old."""
    try:
        m = re.search(r"/assets/(index-[\w-]+\.js)", (WEB_DIST / "index.html").read_text())
    except OSError:
        return None
    return m.group(1) if m else None


class State:
    ward = None
    hub = Hub()
    store: Store | None = None
    poller = None
    loop_task: asyncio.Task | None = None


S = State()


class IncidentAction(BaseModel):
    incident_id: str = Field(min_length=1, max_length=64)
    by: str = Field(default="nurse (dashboard)", min_length=1, max_length=80)


class Ack(BaseModel):
    """The dashboard always sends incident_id, so an old tab can never acknowledge a newer alert."""
    incident_id: str | None = Field(default=None, min_length=1, max_length=64)
    by: str = Field(default="nurse (dashboard)", min_length=1, max_length=80)
    channel: Literal["dashboard", "phone"] = "dashboard"
    actions: list[str] | None = None
    verdict: str | None = None


class BedsideCheck(IncidentAction):
    outcome: Literal["concern_observed", "no_concern_observed", "unable_to_assess"]


class CareNote(BaseModel):
    actions: list[str] | None = None
    verdict: str | None = None


class ScaleChoice(BaseModel):
    scale: str = ""


class PhoneReport(BaseModel):
    """What the phone page (/call) did with a call. Only logged: it can never change an alert."""
    model_config = ConfigDict(extra="forbid")
    incident_id: str = Field(min_length=1, max_length=64)
    person: Literal["nurse_1", "nurse_2", "guardian"]
    status: Literal["ringing", "answered", "declined", "missed"]


async def ward_loop() -> None:
    next_t = time.time()
    while True:
        next_t += 1.0
        try:
            await asyncio.to_thread(S.ward.tick, time.time())
        except Exception:
            log.exception("tick failed")
        await asyncio.sleep(max(0.0, next_t - time.time()))
        if time.time() - next_t > 3:  # fell far behind (laptop slept): resync
            next_t = time.time()


def create_app(start_loop: bool = True, speak: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from silentsignal.server.ward import Ward

        settings.ensure_dirs()
        S.store = Store(settings.db_path)
        S.hub = Hub()
        S.hub.bind(asyncio.get_running_loop())
        S.ward = Ward(S.store, S.hub.broadcast, speak=speak, broadcast_latest=S.hub.broadcast_latest)
        if public_demo():  # clips from the real camera sessions must not be reachable
            from silentsignal.alerts import evidence

            evidence.EVIDENCE_DIR = settings.data_dir / "demo" / "evidence"
        S.ward.start()  # opens the camera on this (main) thread
        S.poller = telegram.AckPoller(
            lambda bed, who, incident: S.ward.acknowledge(bed, by=who, channel="telegram", incident_id=incident)
        ).start()
        if start_loop:
            S.loop_task = asyncio.create_task(ward_loop())
        log.info("ward ready: beds %s, live bed %s, simulate=%s, mock_apis=%s, model=%s",
                 list(S.ward.beds), S.ward.live_id, settings.simulate, settings.mock_apis,
                 S.ward.beds[S.ward.live_id].engine.model.kind)
        yield
        if S.loop_task:
            S.loop_task.cancel()
        S.poller.stop()
        S.ward.stop()
        await S.hub.stop()
        S.store.close()

    app = FastAPI(title="SilentSignal", lifespan=lifespan)

    @app.middleware("http")
    async def tunnel_guard(request: Request, call_next):
        """Requests that arrive through a public tunnel (cloudflared / ngrok add these headers) may
        only reach the webhooks; the dashboard and API stay on this laptop and the local network."""
        via_tunnel = any(h in request.headers for h in TUNNEL_HEADERS)
        if via_tunnel and not tunnel_may(request.method, request.url.path):
            return JSONResponse({"detail": "only /webhooks/ is reachable through the public tunnel"}, status_code=403)
        return await call_next(request)
    app.add_middleware(LocalNetworkOnly)
    app.include_router(make_router(lambda: S.ward))

    def ward():
        if S.ward is None:
            raise HTTPException(503, "starting")
        return S.ward

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "simulate": settings.simulate, "mock_apis": settings.mock_apis,
                "beds": list(S.ward.beds) if S.ward else []}

    @app.get("/api/beds")
    def beds() -> dict:
        w = ward()
        return {"beds": [w.summary(b) for b in w.beds], "live_bed": w.live_id}

    @app.get("/api/beds/{bed}")
    def bed_detail(bed: str) -> dict:
        w = ward()
        if bed not in w.beds:
            raise HTTPException(404, "no such bed")
        return w.detail(bed)

    @app.post("/api/beds/{bed}/ack")
    def ack(bed: str, body: Ack) -> dict:
        if body.channel == "phone" and body.incident_id is None:
            raise HTTPException(422, "a phone acknowledgement needs the incident_id")
        if not ward().acknowledge(bed, by=body.by, channel=body.channel, incident_id=body.incident_id,
                                  actions=body.actions, verdict=body.verdict):
            raise HTTPException(409, "This alert is no longer waiting for acknowledgement.")
        return {"ok": True}

    @app.post("/api/beds/{bed}/phone")
    def phone_report(bed: str, body: PhoneReport) -> dict:
        if not ward().record_phone(bed, body.incident_id, body.person, body.status):
            raise HTTPException(409, "This person was not called for the bed's current alert.")
        return {"ok": True}

    @app.post("/api/beds/{bed}/bedside-check")
    def bedside_check(bed: str, body: BedsideCheck) -> dict:
        if not ward().record_bedside_check(bed, body.incident_id, body.outcome, body.by):
            raise HTTPException(409, "This incident has changed or already has a different bedside check.")
        return {"ok": True}

    @app.post("/api/beds/{bed}/care")
    def care_note(bed: str, body: CareNote) -> dict:
        return ward().note_care(bed, body.actions or [], body.verdict)

    @app.post("/api/beds/{bed}/calibrate")
    def calibrate(bed: str) -> dict:
        return {"ok": ward().calibrate(bed)}

    @app.post("/api/beds/{bed}/scale")
    def set_scale(bed: str, body: ScaleChoice) -> dict:
        if not ward().set_scale(bed, body.scale.strip().lower()):
            raise HTTPException(400, "unknown bed or scale (painad, flacc, cpot)")
        return {"ok": True}

    @app.get("/api/events")
    def events(bed: str | None = None, since: float = 0, limit: int = Query(300, ge=1, le=5000)) -> dict:
        ward()  # 503 while starting
        return {"events": S.store.events(bed, since, limit)}

    @app.post("/api/summary")
    async def summary(hours: float = Query(12, gt=0, le=168)) -> dict:
        return await asyncio.to_thread(ward().shift_summary, hours)

    @app.get("/api/evidence/{name}")
    def evidence_clip(name: str):
        from silentsignal.alerts.evidence import safe_path

        p = safe_path(name)
        if p is None:
            raise HTTPException(404, "no such clip")
        return FileResponse(p, media_type="image/gif", headers={"Cache-Control": "private, max-age=3600"})

    @app.post("/api/pulse")
    async def pulse(request: Request) -> dict:
        """Pi agent posts pulse numbers + live waveform twice per second; the reply is the bed status for OLED/buzzer."""
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise HTTPException(400, "expected a JSON object")
        bed = str(body.get("bed") or settings.live_bed)[:8]
        return ward().pi_post(bed, body, ip=request.client.host if request.client else None)

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if any(h in sock.headers for h in TUNNEL_HEADERS) and not public_demo():  # the http guard above does not see WebSockets
            await sock.close(code=1008)
            return
        await sock.accept()
        w = ward()
        build, mine = web_build(), sock.query_params.get("build")
        if sock.query_params.get("client") == "call":
            log.info("phone call page connected")
        elif build:
            log.info("dashboard connected: %s", "current page" if mine == build else "OLD page, needs a refresh")
        await sock.send_json({"type": "hello", "build": build, "simulate": settings.simulate, "mock_apis": settings.mock_apis,
                              "live_bed": w.live_id, "beds": [w.summary(b) for b in w.beds],
                              "events": S.store.events(since=time.time() - 6 * 3600, limit=300),
                              "history": list(w.history), "pi_wave": w.pi_stream.snapshot(w.live_id)})
        S.hub.clients.add(sock)
        try:
            while True:
                await sock.receive_text()  # keepalive; commands go through REST
        except WebSocketDisconnect:
            pass
        finally:
            S.hub.clients.discard(sock)

    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        dist_root = WEB_DIST.resolve()

        @app.get("/call", include_in_schema=False)
        @app.get("/call/", include_in_schema=False)
        def call_page():
            """The phone page that simulates the nurse's call (docs/PHONE_CALL.md)."""
            page = WEB_DIST / "call.html"
            if not page.is_file():  # never fall back to the dashboard: on a phone that looks like it worked
                raise HTTPException(503, "phone page not built: run `make web-build`")
            return FileResponse(page, headers={"Cache-Control": "no-cache"})

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith(("api/", "webhooks/")):  # a mistyped address must not look like it worked
                raise HTTPException(404, "not found")
            # resolve first, then require the file to be INSIDE web/dist (blocks ../ traversal to .env etc.)
            f = (WEB_DIST / path).resolve()
            if path and f.is_file() and f.is_relative_to(dist_root):
                return FileResponse(f)
            # always re-check the page itself, or the browser may keep running an old dashboard
            return FileResponse(WEB_DIST / "index.html", headers={"Cache-Control": "no-cache"})
    else:
        @app.get("/", include_in_schema=False)
        def root():
            return JSONResponse({"ok": True, "hint": "dashboard not built: run `make web` (dev) or `make web-build`"})

    return app


app = create_app()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    log.info("starting server simulate=%s mock_apis=%s", settings.simulate, settings.mock_apis)
    socks = listen_sockets(settings.server_host, settings.server_port)
    uvicorn.Server(uvicorn.Config(app, log_level="warning", proxy_headers=False)).run(sockets=socks)


if __name__ == "__main__":
    main()
