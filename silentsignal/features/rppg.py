"""Contactless heart rate (remote photoplethysmography, rPPG) from the face camera.

Each heartbeat slightly changes skin colour. For every camera frame we keep ONLY the mean
R, G, B of forehead + cheek regions (located with the face-mesh landmarks); no pixels are
stored. Over ~10 s, the POS algorithm (Wang et al., "Algorithmic Principles of Remote PPG",
IEEE TBME 2017) turns those colour traces into a pulse signal; a 0.7-3.5 Hz band-pass and a
Welch spectrum give the BPM, and the spectral SNR says how trustworthy it is.

Experimental: enabled with RPPG=1, used only when the Pi sensor is offline, never alerts on
its own (same rules as the finger sensor), and not validated until compared against a real
pulse sensor (see docs/METRICS.md).
"""
from __future__ import annotations

import collections

import numpy as np
from scipy.signal import butter, filtfilt, welch

# Face Mesh landmark polygons (MediaPipe 468/478 topology)
FOREHEAD = [10, 338, 297, 332, 284, 251, 301, 293, 334, 296, 336, 9, 107, 66, 105, 63, 71, 21, 54, 103, 67, 109]
LEFT_CHEEK = [116, 117, 118, 119, 100, 142, 203, 206, 216, 192, 213, 147, 123]
RIGHT_CHEEK = [345, 346, 347, 348, 329, 371, 423, 426, 436, 416, 433, 376, 352]
ROIS = (FOREHEAD, LEFT_CHEEK, RIGHT_CHEEK)

FS = 30.0                 # resampling rate (Hz)
WINDOW_S = 10.0           # analysis window
MIN_S = 8.0               # need at least this much trace
MIN_FPS = 12.0            # camera frames per second actually received
BAND = (0.7, 3.5)         # 42..210 bpm
POS_WIN_S = 1.6
SNR_MIN_DB = 2.0          # below this the estimate is reported as not present
MAX_ENERGY = 0.35         # only while the patient is still


def roi_mean_rgb(frame_bgr: np.ndarray, landmarks: np.ndarray) -> np.ndarray | None:
    """Mean RGB inside the forehead + cheek polygons. landmarks: (N, 2) normalised x, y."""
    import cv2

    h, w = frame_bgr.shape[:2]
    if landmarks is None or len(landmarks) < 468:
        return None
    mask = np.zeros((h, w), np.uint8)
    for poly in ROIS:
        pts = np.round(landmarks[poly] * [w, h]).astype(np.int32)
        cv2.fillPoly(mask, [cv2.convexHull(pts)], 255)
    if mask.sum() < 255 * 400:  # face too small / mostly out of frame
        return None
    b, g, r, _ = cv2.mean(frame_bgr, mask=mask)
    return np.array([r, g, b], np.float64)


def pos_signal(rgb: np.ndarray, fs: float = FS) -> np.ndarray:
    """POS pulse signal from an (N, 3) RGB trace sampled at fs."""
    n = len(rgb)
    win = int(POS_WIN_S * fs)
    h = np.zeros(n)
    proj = np.array([[0.0, 1.0, -1.0], [-2.0, 1.0, 1.0]])
    for start in range(0, n - win + 1):
        c = rgb[start:start + win].T                     # 3 x win
        mean = c.mean(axis=1, keepdims=True)
        if np.any(mean <= 0):
            continue
        s = proj @ (c / mean)                            # 2 x win
        std1 = s[1].std()
        alpha = s[0].std() / std1 if std1 > 1e-9 else 0.0
        p = s[0] + alpha * s[1]
        h[start:start + win] += p - p.mean()
    return h


def estimate_bpm(ts: np.ndarray, rgb: np.ndarray) -> dict:
    """ts: (N,) seconds, rgb: (N, 3). Returns {bpm, snr_db, present}."""
    out = {"bpm": None, "snr_db": None, "present": False}
    if len(ts) < 2 or ts[-1] - ts[0] < MIN_S or len(ts) / (ts[-1] - ts[0]) < MIN_FPS:
        return out
    grid = np.arange(ts[0], ts[-1], 1.0 / FS)
    res = np.column_stack([np.interp(grid, ts, rgb[:, k]) for k in range(3)])
    sig = pos_signal(res)
    b, a = butter(2, BAND, btype="bandpass", fs=FS)
    sig = filtfilt(b, a, sig)
    f, pxx = welch(sig, fs=FS, nperseg=min(len(sig), int(FS * 8)), nfft=2048)
    band = (f >= BAND[0]) & (f <= BAND[1])
    if not band.any() or pxx[band].sum() <= 0:
        return out
    fb, pb = f[band], pxx[band]
    peak = fb[np.argmax(pb)]
    near = (np.abs(fb - peak) <= 0.1) | (np.abs(fb - 2 * peak) <= 0.2)   # fundamental + first harmonic
    signal_p, noise_p = pb[near].sum(), pb[~near].sum()
    snr_db = 10 * np.log10(signal_p / noise_p) if noise_p > 0 else 30.0
    out.update(bpm=round(float(peak * 60), 1), snr_db=round(float(snr_db), 1), present=bool(snr_db >= SNR_MIN_DB))
    return out


class RPPG:
    def __init__(self, seconds: float = WINDOW_S + 2):
        self.buf: collections.deque[tuple[float, np.ndarray]] = collections.deque()
        self.seconds = seconds

    def push(self, frame_bgr: np.ndarray, landmarks: np.ndarray | None, t: float) -> None:
        rgb = roi_mean_rgb(frame_bgr, landmarks) if landmarks is not None else None
        if rgb is None:
            self.buf.clear()  # gaps break the trace; start over
            return
        self.buf.append((t, rgb))
        while self.buf and t - self.buf[0][0] > self.seconds:
            self.buf.popleft()

    def estimate(self, t: float, movement_energy: float | None = None) -> dict:
        if not self.buf or t - self.buf[-1][0] > 1.0:
            return {"bpm": None, "snr_db": None, "present": False}
        ts = np.array([x[0] for x in self.buf])
        rgb = np.array([x[1] for x in self.buf])
        keep = ts >= t - WINDOW_S
        out = estimate_bpm(ts[keep], rgb[keep])
        if movement_energy is not None and movement_energy > MAX_ENERGY:
            out["present"] = False  # motion swamps the colour signal
        return out
