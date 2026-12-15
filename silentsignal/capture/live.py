"""Live feature source: camera -> face + pose, mic -> YAMNet, Pi -> pulse.

Produces the per-second feature frame (the contract every module agrees on). Raw frames and
audio stay in memory only and are never written anywhere.
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from typing import Callable

from silentsignal.config import settings
from silentsignal.features.pulse_client import PulseClient

log = logging.getLogger(__name__)


class LiveSource:
    def __init__(self, bed: str | None = None, pulse: PulseClient | None = None,
                 use_camera: bool = True, use_mic: bool = True):
        self.bed = bed or settings.live_bed
        self.pulse = pulse or PulseClient()
        self.use_camera, self.use_mic = use_camera, use_mic
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.face = self.pose = self.audio = None
        self.cam = self.mic = None
        self.vision_fps = 0.0
        # evidence replay: the last ~40 s of landmark points only (no pixels), at ~6 fps, RAM only
        self.trace: collections.deque[dict] = collections.deque(maxlen=240)
        self.status: dict[str, str] = {"camera": "off", "mic": "off"}
        self.on_mesh: Callable[[dict], None] | None = None  # called for every camera frame (face dots only)
        self.on_sound: Callable[[dict], None] | None = None  # called 10 times a second (loudness number only)

    # -- lifecycle --
    def start(self) -> "LiveSource":
        if self.use_camera:
            from silentsignal.capture.camera import Camera
            from silentsignal.features.face import FaceAnalyzer
            from silentsignal.features.pose import PoseAnalyzer

            self.cam = Camera(settings.camera_index).start()  # opened on this (main) thread
            if self.cam.failed:
                self.status["camera"] = "unavailable"
                log.error("camera unavailable: face and movement will report present=false")
            else:
                self.face, self.pose = FaceAnalyzer(), PoseAnalyzer()
                self.status["camera"] = "on"
                self._spawn(self._vision_loop, "vision")
        if self.use_mic:
            try:
                from silentsignal.capture.mic import Mic
                from silentsignal.features.audio import AudioAnalyzer

                self.mic = Mic().start()
                self.audio = AudioAnalyzer()
                self.status["mic"] = "on"
                self._spawn(self._audio_loop, "audio")
            except Exception as e:  # no input device etc.
                self.status["mic"] = "unavailable"
                log.error("mic unavailable: %s", e)
        return self

    def _spawn(self, fn, name: str) -> None:
        th = threading.Thread(target=fn, name=name, daemon=True)
        th.start()
        self._threads.append(th)

    def stop(self) -> None:
        self._stop.set()
        for th in self._threads:
            th.join(timeout=2)
        if self.cam:
            self.cam.stop()
        if self.mic:
            self.mic.stop()
        for a in (self.face, self.pose, self.audio):
            if a is not None:
                a.close()

    # -- workers --
    def _vision_loop(self) -> None:
        n, t0 = 0, time.time()
        started = time.time()
        while not self._stop.is_set():
            frame, t = self.cam.read()
            if frame is None:
                age = self.cam.last_frame_age()
                if (age is None and time.time() - started > 4) or (age is not None and age > 3):
                    self.status["camera"] = "no frames"   # opened but no pictures, e.g. MacBook lid closed
                time.sleep(0.005)
                continue
            self.status["camera"] = "on"
            try:
                self.face.process(frame, t)
                if self.on_mesh is not None:  # before pose, so the dots reach the dashboard sooner
                    snap = self.face.snapshot(t)
                    self.on_mesh({"t": round(t, 3), "points": self.face.preview_points(),
                                  "pspi": snap.get("pspi"), "fps": round(self.vision_fps, 1)})
                self.pose.process(frame, t)
                if not self.trace or t - self.trace[-1]["t"] >= 0.16:
                    pose = self.pose.landmarks
                    self.trace.append({"t": t, "face": self.face.preview_points(),
                                       "pose": None if pose is None else [[round(float(x), 3), round(float(y), 3)]
                                                                          for x, y in pose]})
            except Exception:
                log.exception("vision step failed")
            n += 1
            if time.time() - t0 >= 2.0:
                self.vision_fps = n / (time.time() - t0)
                n, t0 = 0, time.time()

    def _audio_loop(self) -> None:
        from silentsignal.features.audio import WINDOW, loudness_db

        next_classify = next_retry = 0.0
        while not self._stop.is_set():
            time.sleep(0.1)
            now = time.time()
            if not self.mic.alive(now):  # the buffer would hold old sound for ever: never analyse that
                if self.status["mic"] != "no audio":
                    log.warning("microphone stopped sending sound; trying to reopen it")
                self.status["mic"] = "no audio"
                self.audio.lost()
                self._send_sound(None)
                if now >= next_retry:
                    next_retry = now + 3.0
                    try:
                        self.mic.restart()
                    except Exception as e:
                        log.warning("microphone not available yet: %s", e)
                continue
            x = self.mic.window(WINDOW)
            if x is None:
                continue
            try:
                if now >= next_classify:
                    next_classify = now + 0.5
                    snap = self.audio.process(x, now)
                    self.status["mic"] = "blocked" if snap.get("blocked") else "on"
                self._send_sound(loudness_db(x[-1600:]))  # last 0.1 s
            except Exception:
                log.exception("audio step failed")

    def _send_sound(self, db: float | None) -> None:
        """Live mic meter: a loudness number and the name of the strongest sound class. Never audio."""
        if self.on_sound is not None:
            heard = self.audio.heard
            self.on_sound({"db": db, "status": self.status["mic"], "mic": self.mic.name,
                           "heard": heard[0] if heard else None, "heard_p": heard[1] if heard else None})

    # -- output --
    def frame(self, t: float | None = None) -> dict:
        t = t or time.time()
        face = self.face.snapshot(t) if self.face else {"present": False}
        movement = self.pose.snapshot(t) if self.pose else {"present": False}
        sound = self.audio.snapshot(t) if self.audio else {"present": False}
        pulse = self.pulse.snapshot(self.bed, t)
        out = {"bed": self.bed, "t": round(t, 3), "face": face, "movement": movement, "sound": sound, "pulse": pulse}
        if self.face is not None and self.face.rppg is not None:
            out["pulse_cam"] = self.face.rppg.estimate(t, movement.get("energy"))
        return out

    def trace_snapshot(self) -> list[dict]:
        return list(self.trace)

    def preview(self) -> list | None:
        return self.face.preview_points() if self.face else None
