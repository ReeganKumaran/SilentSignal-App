"""Threaded OpenCV camera: always hands out the latest frame (never queues old ones).

Works with the laptop webcam or a USB webcam on the Pi: only CAMERA_INDEX changes.
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

log = logging.getLogger(__name__)


class Camera:
    def __init__(self, index: int = 0, width: int = 640, height: int = 480):
        self.index, self.width, self.height = index, width, height
        self._frame: np.ndarray | None = None
        self._t = 0.0
        self._seq = 0
        self._read_seq = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.ok = False
        self.failed = False

    def start(self) -> "Camera":
        """Open the device in the calling thread (macOS asks for camera permission on the main
        thread only), then read frames in a background thread."""
        import cv2

        cap = None
        # the configured index first; if it no longer exists (e.g. an iPhone Continuity Camera that took
        # index 0 has gone away and the MacBook camera moved), fall back to the others
        for idx in dict.fromkeys([self.index, 0, 1, 2, 3]):
            c = cv2.VideoCapture(idx)
            if c.isOpened():
                if idx != self.index:
                    log.warning("camera %s is not available; using camera %s instead "
                                "(check with: python -m silentsignal.capture.camera --list)", self.index, idx)
                    self.index = idx
                cap = c
                break
            c.release()
        if cap is None:
            log.error("no camera could be opened (check macOS camera permission)")
            self.failed = True
            return self
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self.ok = True
        self._thread = threading.Thread(target=self._run, args=(cap,), name="camera", daemon=True)
        self._thread.start()
        return self

    def _run(self, cap) -> None:
        import cv2

        while not self._stop.is_set():
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.02)
                continue
            if frame.shape[1] != self.width:
                frame = cv2.resize(frame, (self.width, self.height))
            with self._lock:
                self._frame, self._t = frame, time.time()
                self._seq += 1
        cap.release()

    def wait_ready(self, timeout: float = 8.0) -> bool:
        """Block until the first frame arrives; False if the camera failed or timed out."""
        end = time.time() + timeout
        while time.time() < end and not self.failed:
            with self._lock:
                if self._frame is not None:
                    return True
            time.sleep(0.05)
        return False

    def last_frame_age(self) -> float | None:
        """Seconds since the last frame arrived (None if none ever did)."""
        with self._lock:
            return None if self._frame is None else time.time() - self._t

    def read(self) -> tuple[np.ndarray | None, float]:
        """Latest frame not yet returned, or (None, 0) if there is no new one."""
        with self._lock:
            if self._frame is None or self._seq == self._read_seq:
                return None, 0.0
            self._read_seq = self._seq
            return self._frame, self._t

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)


def probe_cameras(max_index: int = 5, seconds: float = 2.0) -> list[dict]:
    """Open each camera index briefly and report its resolution and whether a face / body is in view.
    Frames stay in memory and are discarded. OpenCV's index order does NOT always match the
    order macOS lists cameras in (an iPhone Continuity Camera can take index 0)."""
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    from silentsignal.config import settings

    face = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(settings.assets_dir / "face_landmarker.task")),
        running_mode=vision.RunningMode.IMAGE, num_faces=1,
        min_face_detection_confidence=0.3, min_face_presence_confidence=0.3))
    pose = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(settings.assets_dir / "pose_landmarker_lite.task")),
        running_mode=vision.RunningMode.IMAGE, min_pose_detection_confidence=0.3))
    out = []
    for idx in range(max_index):
        cap = cv2.VideoCapture(idx)
        if not cap.isOpened():
            continue
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        frame, t0 = None, time.time()
        while time.time() - t0 < seconds:  # let auto-exposure settle
            ok, f = cap.read()
            if ok:
                frame = f
        cap.release()
        if frame is None:
            out.append({"index": idx, "frames": False})
            continue
        img = mp.Image(image_format=mp.ImageFormat.SRGB,
                       data=np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        out.append({"index": idx, "frames": True, "size": f"{frame.shape[1]}x{frame.shape[0]}",
                    "brightness": round(float(frame.mean()), 1),
                    "face": bool(face.detect(img).face_landmarks), "body": bool(pose.detect(img).pose_landmarks)})
    face.close()
    pose.close()
    return out


def main() -> None:
    import argparse
    import subprocess

    from silentsignal.config import settings

    ap = argparse.ArgumentParser(description="Find the right CAMERA_INDEX")
    ap.add_argument("--list", action="store_true", help="probe camera indexes (sit in front of the camera)")
    ap.parse_args()
    try:
        names = subprocess.run(["system_profiler", "SPCameraDataType"], capture_output=True, text=True, timeout=10).stdout
        listed = [ln.strip().rstrip(":") for ln in names.splitlines() if ln.startswith("    ") and not ln.startswith("      ")]
        if listed:
            print("macOS cameras (this order may differ from OpenCV's indexes):", ", ".join(listed))
    except Exception:
        pass
    print(f"current CAMERA_INDEX = {settings.camera_index}\n")
    found = probe_cameras()
    for c in found:
        if not c["frames"]:
            print(f"  index {c['index']}: opens but sends no frames")
            continue
        hint = "  <- face in view" if c["face"] else ("  <- person in view" if c["body"] else "")
        cur = "  (current)" if c["index"] == settings.camera_index else ""
        print(f"  index {c['index']}: {c['size']}  brightness {c['brightness']:5.1f}  face={c['face']!s:5}  "
              f"body={c['body']!s:5}{hint}{cur}")
    if not found:
        print("  no camera could be opened (check macOS camera permission for this terminal app)")
    good = [c["index"] for c in found if c.get("face")]
    if good and settings.camera_index not in good:
        print(f"\nSet CAMERA_INDEX={good[0]} in .env (the current index does not see a face).")


if __name__ == "__main__":
    main()
