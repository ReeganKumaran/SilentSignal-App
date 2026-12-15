"""FastAPI server: 1 Hz ward loop, WebSocket /ws, REST API, Pi endpoint, webhooks, dashboard.

    make run   (SIMULATE / MOCK_APIS from .env)
    make sim   (SIMULATE=1 MOCK_APIS=1: no camera, mic, Pi or API keys needed)
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from silentsignal.config import ROOT, settings
from silentsignal.integrations import telegram
from silentsignal.server.webhooks import make_router
from silentsignal.server.ws import Hub
from silentsignal.storage.db import Store

log = logging.getLogger("silentsignal")
WEB_DIST = ROOT / "web" / "dist"
TUNNEL_HEADERS = ("cf-connecting-ip", "cf-ray", "ngrok-trace-id", "x-forwarded-for")


class State:
    ward = None
    hub = Hub()
    store: Store | None = None
    poller = None
    loop_task: asyncio.Task | None = None


S = State()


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
        S.ward = Ward(S.store, S.hub.broadcast, speak=speak)
        S.ward.start()  # opens the camera on this (main) thread
        S.poller = telegram.AckPoller(lambda bed, who: S.ward.acknowledge(bed, by=who, channel="telegram")).start()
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
        if via_tunnel and not request.url.path.startswith("/webhooks/"):
            return JSONResponse({"detail": "only /webhooks/ is reachable through the public tunnel"}, status_code=403)
        return await call_next(request)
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
    async def ack(bed: str, request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = {}
        ok = ward().acknowledge(bed, by=str(body.get("by") or "nurse (dashboard)"), channel="dashboard",
                                actions=body.get("actions"), verdict=body.get("verdict"))
        return {"ok": ok}

    @app.post("/api/beds/{bed}/care")
    async def care_note(bed: str, request: Request) -> dict:
        body = await request.json()
        return await asyncio.to_thread(ward().note_care, bed, body.get("actions") or [], body.get("verdict"))

    @app.post("/api/beds/{bed}/calibrate")
    def calibrate(bed: str) -> dict:
        return {"ok": ward().calibrate(bed)}

    @app.post("/api/beds/{bed}/scale")
    async def set_scale(bed: str, request: Request) -> dict:
        body = await request.json()
        ok = ward().set_scale(bed, str(body.get("scale", "")).lower())
        if not ok:
            raise HTTPException(400, "unknown bed or scale (painad, flacc, cpot)")
        return {"ok": True}

    @app.get("/api/events")
    def events(bed: str | None = None, since: float = 0, limit: int = 300) -> dict:
        return {"events": S.store.events(bed, since, limit)}

    @app.post("/api/summary")
    async def summary(hours: float = 12) -> dict:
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
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "expected a JSON object")
        bed = str(body.get("bed") or settings.live_bed)[:8]
        return ward().pi_post(bed, body, ip=request.client.host if request.client else None)

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        w = ward()
        await sock.send_json({"type": "hello", "simulate": settings.simulate, "mock_apis": settings.mock_apis,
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

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            # resolve first, then require the file to be INSIDE web/dist (blocks ../ traversal to .env etc.)
            f = (WEB_DIST / path).resolve()
            if path and f.is_file() and f.is_relative_to(dist_root):
                return FileResponse(f)
            return FileResponse(WEB_DIST / "index.html")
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
    uvicorn.run(app, host=settings.server_host, port=settings.server_port, log_level="warning")


if __name__ == "__main__":
    main()
