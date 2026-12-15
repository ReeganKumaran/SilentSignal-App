"""MOCK_APIS=1: every outbound action is logged instead of sent, so the demo runs offline."""
from __future__ import annotations

import collections
import logging
import time

log = logging.getLogger("silentsignal.mock")

# recent mock actions (shown on the dashboard timeline and used by tests)
RECENT: collections.deque[dict] = collections.deque(maxlen=200)


def record(service: str, action: str, **detail) -> dict:
    item = {"t": time.time(), "service": service, "action": action, "mock": True, **detail}
    RECENT.append(item)
    safe = {k: v for k, v in detail.items() if k not in ("text",)}
    log.info("[MOCK %s] %s %s", service, action, safe)
    return item
