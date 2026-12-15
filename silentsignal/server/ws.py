"""WebSocket hub: thread-safe broadcast of ticks, events and actions to every dashboard."""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket

log = logging.getLogger(__name__)


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queue: asyncio.Queue | None = None
        self._task: asyncio.Task | None = None
        self._latest: dict[str, dict] = {}  # newest message per key, for streams where old ones are worthless

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.queue = asyncio.Queue(maxsize=1000)
        self._task = loop.create_task(self._pump())

    def broadcast(self, msg: dict) -> None:
        """Callable from any thread."""
        if self.loop is None or self.queue is None:
            return
        try:
            self.loop.call_soon_threadsafe(self._put, msg)
        except RuntimeError:
            pass  # loop closed during shutdown

    def broadcast_latest(self, key: str, msg: dict) -> None:
        """For fast streams (face dots, 30/s). Only the newest message per key waits in the queue, so a
        slow dashboard skips dots and can never push an alert out of the queue. Callable from any thread."""
        if self.loop is None or self.queue is None or not self.clients:
            return
        try:
            self.loop.call_soon_threadsafe(self._put_latest, key, msg)
        except RuntimeError:
            pass

    def _put_latest(self, key: str, msg: dict) -> None:
        waiting = key in self._latest
        self._latest[key] = msg
        if not waiting:
            self._put({"_latest": key})

    def _put(self, msg: dict) -> None:
        if self.queue.full():
            try:
                dropped = self.queue.get_nowait()
                self._latest.pop(dropped.get("_latest"), None)
            except asyncio.QueueEmpty:
                pass
        self.queue.put_nowait(msg)

    async def _pump(self) -> None:
        while True:
            msg = await self.queue.get()
            if "_latest" in msg:
                msg = self._latest.pop(msg["_latest"], None)
                if msg is None:
                    continue
            if not self.clients:
                continue
            data = json.dumps(msg, default=str)
            dead = []
            for ws in list(self.clients):
                try:
                    await ws.send_text(data)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self.clients.discard(ws)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
