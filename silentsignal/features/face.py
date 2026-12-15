"""Face pain features: MediaPipe Face Landmarker blendshapes -> PSPI-style action units.

    python -m silentsignal.features.face --debug
shows a landmark-only overlay (mesh drawn on a blank canvas, never the raw face) and prints scores.
"""
from __future__ import annotations

import argparse
import time

import numpy as np

from silentsignal.config import settings
from silentsignal.features.common import EMA, SustainTimer, clip01

MODEL_PATH = settings.assets_dir / "face_landmarker.task"

EYE_CLOSED_THRESHOLD = 0.5   # mean eyeBlink above this = eyes closed
EYE_CLOSED_SUSTAIN_S = 1.0   # AU43 only counts after this long (ignores normal blinks)
FACE_LOST_GRACE_S = 0.5      # keep last values this long before reporting present=false

# Subset of the 478 mesh points sent to the dashboard preview (every 4th point keeps the shape).
PREVIEW_STRIDE = 4


def _mean(bs: dict, *names: str) -> float:
    return sum(bs.get(n, 0.0) for n in names) / len(names)


def action_units(bs: dict) -> dict:
    """Map ARKit-style blendshape scores (0..1) to PSPI action-unit proxies (0..1)."""
    return {
        "brow_down": _mean(bs, "browDownLeft", "browDownRight"),                      # AU4
        "eye_squint": max(_mean(bs, "eyeSquintLeft", "eyeSquintRight"),                # AU6/7
                          _mean(bs, "cheekSquintLeft", "cheekSquintRight")),
        "nose_upper_lip": max(_mean(bs, "noseSneerLeft", "noseSneerRight"),            # AU9/10
                              _mean(bs, "mouthUpperUpLeft", "mouthUpperUpRight")),
        "blink": _mean(bs, "eyeBlinkLeft", "eyeBlinkRight"),                           # raw AU43
    }


def pspi(brow_down: float, eye_squint: float, nose_upper_lip: float, eye_closure: float) -> float:
    """PSPI = AU4 + max(AU6,AU7) + max(AU9,AU10) + AU43 on its native 0..16 scale
    (AU4/6/7/9/10 are 0..5 intensities, AU43 is 0..1), normalised to 0..1."""
    return clip01((5 * brow_down + 5 * eye_squint + 5 * nose_upper_lip + 1 * eye_closure) / 16.0)


class FaceAnalyzer:
    """Feed BGR frames with timestamps; read `snapshot()` for the per-second frame."""

    def __init__(self, tau: float = 0.7):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        opts = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            output_face_blendshapes=True,
        )
        self._lm = vision.FaceLandmarker.create_from_options(opts)
        self._ema = {k: EMA(tau) for k in ("brow_down", "eye_squint", "nose_upper_lip", "eye_closure", "pspi")}
        self._closed = SustainTimer()
        self._last_ts_ms = -1
        self._last_seen: float | None = None
        self.landmarks: np.ndarray | None = None  # (N, 2) normalised x,y of the last detection
        self.rppg = None
        if settings.rppg:
            from silentsignal.features.rppg import RPPG

            self.rppg = RPPG()

    def close(self) -> None:
        self._lm.close()

    def process(self, frame_bgr: np.ndarray, t: float) -> dict:
        import cv2

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        ts = max(self._last_ts_ms + 1, int(t * 1000))
        self._last_ts_ms = ts
        res = self._lm.detect_for_video(img, ts)
        if not res.face_landmarks or not res.face_blendshapes:
            if self._last_seen is None or t - self._last_seen > FACE_LOST_GRACE_S:
                self.landmarks = None
                self._closed.update(False, t)
            if self.rppg:
                self.rppg.push(frame_bgr, None, t)
            return self.snapshot(t)

        self._last_seen = t
        self.landmarks = np.array([(p.x, p.y) for p in res.face_landmarks[0]], dtype=np.float32)
        if self.rppg:
            self.rppg.push(frame_bgr, self.landmarks, t)  # keeps only mean skin colour, never pixels
        bs = {c.category_name: c.score for c in res.face_blendshapes[0]}
        au = action_units(bs)
        held = self._closed.update(au["blink"] > EYE_CLOSED_THRESHOLD, t)
        eye_closure = au["blink"] if held >= EYE_CLOSED_SUSTAIN_S else 0.0
        raw = {
            "brow_down": au["brow_down"],
            "eye_squint": au["eye_squint"],
            "nose_upper_lip": au["nose_upper_lip"],
            "eye_closure": eye_closure,
        }
        raw["pspi"] = pspi(**raw)
        for k, v in raw.items():
            self._ema[k].update(v, t)
        return self.snapshot(t)

    def present(self, t: float) -> bool:
        return self._last_seen is not None and t - self._last_seen <= FACE_LOST_GRACE_S

    def snapshot(self, t: float) -> dict:
        if not self.present(t):
            return {"present": False}
        out = {k: round(e.value or 0.0, 3) for k, e in self._ema.items()}
        out["present"] = True
        return out

    def preview_points(self) -> list[list[float]] | None:
        if self.landmarks is None:
            return None
        pts = self.landmarks[::PREVIEW_STRIDE]
        return [[round(float(x), 3), round(float(y), 3)] for x, y in pts]


def draw_landmarks_only(landmarks: np.ndarray | None, size=(480, 640), scores: dict | None = None) -> np.ndarray:
    """Blank canvas with the mesh points only. The raw face is never drawn."""
    import cv2

    h, w = size
    canvas = np.full((h, w, 3), (236, 241, 243), np.uint8)  # cream (BGR of #F3F1EC)
    if landmarks is not None:
        for x, y in landmarks:
            cv2.circle(canvas, (int(x * w), int(y * h)), 1, (20, 22, 22), -1)
    if scores:
        y0 = 24
        for k in ("pspi", "brow_down", "eye_squint", "nose_upper_lip", "eye_closure"):
            if k in scores:
                cv2.putText(canvas, f"{k:15s} {scores[k]:.2f}", (12, y0), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (31, 77, 255), 1)
                y0 += 22
    return canvas


def main() -> None:
    import cv2

    from silentsignal.capture.camera import Camera

    ap = argparse.ArgumentParser()
    ap.add_argument("--debug", action="store_true", help="show the landmark-only window")
    ap.add_argument("--seconds", type=float, default=0, help="stop after N seconds (0 = until q)")
    args = ap.parse_args()

    cam = Camera(settings.camera_index).start()
    if not cam.wait_ready(8):
        cam.stop()
        raise SystemExit("no camera frames: check CAMERA_INDEX and macOS camera permission for this terminal")
    fa = FaceAnalyzer()
    t0 = time.time()
    n = 0
    last_print = 0.0
    try:
        while not (args.seconds and time.time() - t0 >= args.seconds):
            frame, t = cam.read()
            if frame is None:
                time.sleep(0.01)
                continue
            snap = fa.process(frame, t)
            n += 1
            now = time.time()
            if now - last_print >= 1.0:
                fps = n / (now - t0)
                print(f"fps={fps:5.1f} {snap}", flush=True)
                last_print = now
            if args.debug:
                cv2.imshow("SilentSignal face (landmarks only)", draw_landmarks_only(fa.landmarks, scores=snap))
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        cam.stop()
        fa.close()
        cv2.destroyAllWindows()
        print(f"face pipeline: {n} frames in {time.time() - t0:.1f}s = {n / max(1e-6, time.time() - t0):.1f} fps")


if __name__ == "__main__":
    main()
