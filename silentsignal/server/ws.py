"""WebSocket hub: thread-safe broadcast of ticks, events and actions to every dashboard."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from fastapi import WebSocket

log = logging.getLogger(__name__)

SEND_TIMEOUT_S = 2.0  # a page that takes longer than this to accept a message is dropped; it reconnects by itself


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queue: asyncio.Queue | None = None
        self._task: asyncio.Task | None = None
        self._closing: set[asyncio.Task] = set()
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
            await asyncio.gather(*(self._send(ws, data) for ws in list(self.clients)))

    async def _send(self, ws: WebSocket, data: str) -> None:
        """A phone that left the Wi-Fi keeps its connection open but reads nothing. Without a time limit, waiting
        for it would hold back the alerts of every other phone and dashboard."""
        try:
            await asyncio.wait_for(ws.send_text(data), SEND_TIMEOUT_S)
        except Exception as e:
            self.clients.discard(ws)
            log.info("dropped a page that stopped receiving (%s)", type(e).__name__)
            task = asyncio.create_task(self._close(ws))
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    @staticmethod
    async def _close(ws: WebSocket) -> None:
        with contextlib.suppress(Exception):  # it is gone already in most cases
            await asyncio.wait_for(ws.close(code=1013), SEND_TIMEOUT_S)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
