"""Microphone capture at 16 kHz mono into a ring buffer (audio is never written to disk)."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000


class Mic:
    def __init__(self, seconds: float = 3.0, device: int | str | None = None):
        self._buf = np.zeros(int(SAMPLE_RATE * seconds), np.float32)
        self._filled = 0
        self._lock = threading.Lock()
        self._stream = None
        self.device = device
        self.last_t = 0.0
        self.name = ""  # which microphone is in use, e.g. "MacBook Pro Microphone"

    def _cb(self, indata, frames, time_info, status):  # sounddevice thread
        x = indata[:, 0]
        with self._lock:
            n = len(x)
            self._buf = np.roll(self._buf, -n)
            self._buf[-n:] = x
            self._filled = min(len(self._buf), self._filled + n)
            self.last_t = time.time()

    def start(self) -> "Mic":
        import sounddevice as sd

        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                      blocksize=1600, callback=self._cb, device=self.device)
        self._stream.start()
        self.last_t = time.time()
        try:
            self.name = str(sd.query_devices(self._stream.device)["name"])
        except Exception:
            self.name = ""
        return self

    def restart(self) -> None:
        """Open the microphone again after it went away (device unplugged, iPhone out of range)."""
        import sounddevice as sd

        try:
            self.stop()
        except Exception as e:
            log.debug("closing the lost microphone: %s", e)
        self._stream = None
        with self._lock:
            self._filled = 0  # never analyse sound from before the gap
        sd._terminate()       # PortAudio only re-reads the device list when it is initialised again
        sd._initialize()
        self.start()

    def window(self, n: int) -> np.ndarray | None:
        with self._lock:
            if self._filled < n:
                return None
            return self._buf[-n:].copy()

    def alive(self, t: float | None = None) -> bool:
        return self.last_t > 0 and (t or time.time()) - self.last_t < 1.5

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
