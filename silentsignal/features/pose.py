"""Movement features: MediaPipe Pose Landmarker motion energy + restless / hand-to-torso flags.

Motion energy = mean displacement of upper-body landmarks per second, in shoulder widths.
Fallback when no pose is found: frame-difference energy.

    python -m silentsignal.features.pose --debug
"""
from __future__ import annotations

import argparse
import math
import time

import numpy as np

from silentsignal.config import settings
from silentsignal.features.common import EMA, SustainTimer, clip01

MODEL_PATH = settings.assets_dir / "pose_landmarker_lite.task"

NOSE, L_SH, R_SH, L_EL, R_EL, L_WR, R_WR, L_HIP, R_HIP = 0, 11, 12, 13, 14, 15, 16, 23, 24
TRACKED = (NOSE, L_SH, R_SH, L_EL, R_EL, L_WR, R_WR)
VIS_MIN = 0.5

ENERGY_SCALE = 0.6           # shoulder-widths/s that maps to ~0.63 energy
RESTLESS_THRESHOLD = 0.35    # energy (0..1)
RESTLESS_SUSTAIN_S = 5.0
HAND_TORSO_DIST = 0.55       # in shoulder widths
HAND_TORSO_SUSTAIN_S = 3.0
POSE_LOST_GRACE_S = 0.5


def normalise_energy(shoulder_widths_per_s: float) -> float:
    return clip01(1.0 - math.exp(-max(0.0, shoulder_widths_per_s) / ENERGY_SCALE))


def landmark_energy(prev: np.ndarray, cur: np.ndarray, vis: np.ndarray, sw: float, dt: float) -> float | None:
    """Mean displacement of visible landmarks per second, in shoulder widths. Coordinates in pixels."""
    if dt <= 0 or sw <= 1e-6:
        return None
    m = vis >= VIS_MIN
    if m.sum() < 2:
        return None
    d = np.linalg.norm(cur[m] - prev[m], axis=1).mean()
    return float(d / sw / dt)


def abdomen_point(px: np.ndarray, vis: np.ndarray, sw: float) -> np.ndarray:
    sh_mid = (px[L_SH] + px[R_SH]) / 2
    if vis[L_HIP] >= VIS_MIN and vis[R_HIP] >= VIS_MIN:
        hip_mid = (px[L_HIP] + px[R_HIP]) / 2
        return sh_mid + 0.7 * (hip_mid - sh_mid)
    return sh_mid + np.array([0.0, 1.1 * sw])  # hips out of frame (typical webcam): estimate


def hand_near_torso(px: np.ndarray, vis: np.ndarray, sw: float) -> bool:
    ab = abdomen_point(px, vis, sw)
    targets = [ab]
    if vis[L_HIP] >= VIS_MIN:
        targets.append(px[L_HIP])
    if vis[R_HIP] >= VIS_MIN:
        targets.append(px[R_HIP])
    for wr in (L_WR, R_WR):
        if vis[wr] < VIS_MIN:
            continue
        if min(np.linalg.norm(px[wr] - p) for p in targets) <= HAND_TORSO_DIST * sw:
            return True
    return False


def frame_diff_energy(prev_gray: np.ndarray, gray: np.ndarray) -> float:
    """Fraction of pixels that changed noticeably, scaled to 0..1."""
    diff = np.abs(gray.astype(np.int16) - prev_gray.astype(np.int16))
    return clip01(float((diff > 25).mean()) * 5.0)


class PoseAnalyzer:
    def __init__(self, tau: float = 1.0):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        opts = vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=1,
        )
        self._lm = vision.PoseLandmarker.create_from_options(opts)
        self._energy = EMA(tau)
        self._smooth_px: np.ndarray | None = None
        self._prev_px: np.ndarray | None = None
        self._prev_t: float | None = None
        self._prev_gray: np.ndarray | None = None
        self._restless = SustainTimer()
        self._hand = SustainTimer()
        self._last_seen: float | None = None
        self._last_frame_t: float | None = None
        self._last_ts_ms = -1
        self.source = "none"
        self.landmarks: np.ndarray | None = None  # (33, 2) normalised

    def close(self) -> None:
        self._lm.close()

    def process(self, frame_bgr: np.ndarray, t: float) -> dict:
        import cv2

        h, w = frame_bgr.shape[:2]
        self._last_frame_t = t
        gray = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame_bgr, (160, 120)), cv2.COLOR_BGR2GRAY), (5, 5), 0)
        fd = frame_diff_energy(self._prev_gray, gray) if self._prev_gray is not None else 0.0
        self._prev_gray = gray

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        ts = max(self._last_ts_ms + 1, int(t * 1000))
        self._last_ts_ms = ts
        res = self._lm.detect_for_video(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb), ts)

        energy_raw = None
        hand = False
        if res.pose_landmarks:
            lms = res.pose_landmarks[0]
            vis = np.array([lm.visibility if lm.visibility is not None else 1.0 for lm in lms], np.float32)
            px = np.array([(lm.x * w, lm.y * h) for lm in lms], np.float32)
            self.landmarks = np.array([(lm.x, lm.y) for lm in lms], np.float32)
            if vis[L_SH] >= VIS_MIN and vis[R_SH] >= VIS_MIN:
                sw = float(np.linalg.norm(px[L_SH] - px[R_SH]))
                # light landmark smoothing to suppress detector jitter
                if self._smooth_px is None:
                    self._smooth_px = px.copy()
                else:
                    self._smooth_px += 0.5 * (px - self._smooth_px)
                if self._prev_px is not None and self._prev_t is not None:
                    idx = list(TRACKED)
                    e = landmark_energy(self._prev_px[idx], self._smooth_px[idx], vis[idx], sw, t - self._prev_t)
                    if e is not None:
                        energy_raw = normalise_energy(e)
                self._prev_px, self._prev_t = self._smooth_px.copy(), t
                hand = hand_near_torso(px, vis, sw)
                self._last_seen = t
        else:
            self.landmarks = None

        if energy_raw is not None:
            self.source = "pose"
            self._energy.update(energy_raw, t)
        elif self._last_seen is None or t - self._last_seen > POSE_LOST_GRACE_S:
            self.source = "framediff"
            self._prev_px = None
            self._energy.update(fd, t)

        self._restless.update((self._energy.value or 0.0) > RESTLESS_THRESHOLD, t)
        self._hand.update(hand, t)
        return self.snapshot(t)

    def snapshot(self, t: float) -> dict:
        if self._last_frame_t is None or t - self._last_frame_t > 2.0:
            return {"present": False}
        return {
            "energy": round(self._energy.value or 0.0, 3),
            "restless": self._restless.held(t) >= RESTLESS_SUSTAIN_S,
            "hand_to_torso": self._hand.held(t) >= HAND_TORSO_SUSTAIN_S,
            "source": self.source,
            "present": True,
        }


def main() -> None:
    import cv2

    from silentsignal.capture.camera import Camera

    ap = argparse.ArgumentParser()
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--seconds", type=float, default=0)
    args = ap.parse_args()

    cam = Camera(settings.camera_index).start()
    if not cam.wait_ready(8):
        cam.stop()
        raise SystemExit("no camera frames: check CAMERA_INDEX and macOS camera permission for this terminal")
    pa = PoseAnalyzer()
    t0 = time.time()
    n, last_print = 0, 0.0
    try:
        while not (args.seconds and time.time() - t0 >= args.seconds):
            frame, t = cam.read()
            if frame is None:
                time.sleep(0.01)
                continue
            snap = pa.process(frame, t)
            n += 1
            now = time.time()
            if now - last_print >= 1.0:
                print(f"fps={n / (now - t0):5.1f} {snap}", flush=True)
                last_print = now
            if args.debug:
                canvas = np.full((480, 640, 3), (236, 241, 243), np.uint8)
                if pa.landmarks is not None:
                    for x, y in pa.landmarks:
                        cv2.circle(canvas, (int(x * 640), int(y * 480)), 4, (20, 22, 22), -1)
                cv2.putText(canvas, f"energy {snap.get('energy', 0):.2f} restless={snap.get('restless')} "
                            f"hand={snap.get('hand_to_torso')}", (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (31, 77, 255), 1)
                cv2.imshow("SilentSignal pose (landmarks only)", canvas)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        cam.stop()
        pa.close()
        cv2.destroyAllWindows()
        print(f"pose pipeline: {n} frames in {time.time() - t0:.1f}s = {n / max(1e-6, time.time() - t0):.1f} fps")


if __name__ == "__main__":
    main()
