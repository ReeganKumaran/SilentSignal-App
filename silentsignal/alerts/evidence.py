"""Privacy-safe evidence replay: a short GIF of what led to an alert, built ONLY from landmark
dots and signal numbers. The renderer never receives camera frames or audio, so a clip
cannot contain the patient's image or voice.

Frame layout (480 x 300): face-mesh dots + upper-body skeleton on the left; FACE / SOUND /
MOVEMENT / PULSE bars and the discomfort score with its alert threshold on the right.
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from silentsignal.config import settings

log = logging.getLogger(__name__)

EVIDENCE_DIR = settings.data_dir / "evidence"
CLIP_S = 25
FPS = 5
KEEP_HOURS = 24
NAME_RE = re.compile(r"^[0-9A-Za-z_-]{1,80}\.gif$")

W, H = 480, 300
CREAM, INK, MUTED, ACCENT, TRACK = (243, 241, 236), (22, 22, 20), (139, 135, 125), (255, 77, 31), (226, 223, 214)
SKELETON = [(11, 12), (11, 13), (13, 15), (12, 14), (14, 16), (11, 23), (12, 24), (23, 24)]
MODS = (("face", "FACE"), ("sound", "SOUND"), ("movement", "MOVEMENT"), ("pulse", "PULSE"))


def _font(size: int):
    for path in ("/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _nearest(items: list[dict], t: float) -> dict | None:
    best = None
    for it in items:
        if it["t"] <= t:
            best = it
        else:
            break
    return best or (items[0] if items else None)


def render_clip(bed: str, alert_t: float, headline: str, signals: list[dict], trace: list[dict] | None,
                out_dir: Path | None = None) -> Path | None:
    """signals: [{t, score, threshold, activations{face,sound,movement,pulse}}] at ~1 Hz.
    trace: [{t, face: [[x,y]...] | None, pose: [[x,y]...] | None}] at ~5 fps (None in SIMULATE)."""
    sig = sorted((s for s in signals if alert_t - CLIP_S <= s["t"] <= alert_t + 1), key=lambda s: s["t"])
    if len(sig) < 3:
        return None
    tr = sorted((x for x in (trace or []) if alert_t - CLIP_S <= x["t"] <= alert_t + 1), key=lambda x: x["t"])
    out_dir = out_dir or EVIDENCE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    f_small, f_big = _font(11), _font(14)
    t0 = max(sig[0]["t"], alert_t - CLIP_S)
    times = [t0 + i / FPS for i in range(int((alert_t - t0) * FPS) + 1)]
    thr = sig[-1].get("threshold", 0.45)
    frames: list[Image.Image] = []
    for t in times:
        img = Image.new("RGB", (W, H), CREAM)
        d = ImageDraw.Draw(img)
        # --- left: landmarks only ---
        box = (10, 34, 230, 254)
        d.rectangle(box, fill=(234, 231, 223))
        x = _nearest(tr, t) if tr else None
        if x and (x.get("face") or x.get("pose")):
            bw, bh = box[2] - box[0], box[3] - box[1]

            def P(px, py):
                return box[0] + px * bw, box[1] + py * bh

            pose = x.get("pose")
            if pose and len(pose) > 24:
                for a, b in SKELETON:
                    d.line([P(*pose[a]), P(*pose[b])], fill=MUTED, width=2)
            for px, py in x.get("face") or []:
                cx, cy = P(px, py)
                d.ellipse([cx - 1.4, cy - 1.4, cx + 1.4, cy + 1.4], fill=INK)
        else:
            d.text((box[0] + 22, box[1] + 100), "no landmarks\n(simulated or\nnot in view)", fill=MUTED, font=f_small)
        d.text((box[0], box[3] + 6), "landmarks only · no video", fill=MUTED, font=f_small)
        # --- right: bars + score ---
        s = _nearest(sig, t) or sig[0]
        acts = s.get("activations") or {}
        y = 40
        for key, label in MODS:
            v = acts.get(key)
            d.text((248, y), label, fill=INK, font=f_small)
            d.rectangle([248, y + 15, 468, y + 25], fill=TRACK)
            if v is None:
                d.text((420, y), "n/a", fill=MUTED, font=f_small)
            else:
                d.rectangle([248, y + 15, 248 + int(220 * v), y + 25], fill=ACCENT if v >= 0.3 else INK)
            y += 36
        # score sparkline up to t, with dashed threshold
        gx0, gy0, gx1, gy1 = 248, 196, 468, 252
        d.rectangle([gx0, gy0, gx1, gy1], outline=TRACK)
        ty = gy1 - thr * (gy1 - gy0)
        for xx in range(gx0, gx1, 8):
            d.line([(xx, ty), (xx + 4, ty)], fill=ACCENT)
        pts = [(gx0 + (p["t"] - t0) / max(1e-6, alert_t - t0) * (gx1 - gx0), gy1 - p["score"] * (gy1 - gy0))
               for p in sig if p["t"] <= t]
        if len(pts) >= 2:
            d.line(pts, fill=INK, width=2)
        d.text((gx0, gy1 + 4), f"score {s['score']:.2f} · threshold {thr:.2f}", fill=MUTED, font=f_small)
        # --- header ---
        remain = alert_t - t
        if remain <= 0.5:
            d.rectangle([0, 0, W, 26], fill=ACCENT)
            d.text((10, 6), f"BED {bed} · ALERT · {headline}"[:62], fill=(255, 255, 255), font=f_big)
        else:
            d.text((10, 6), f"BED {bed} · T-{remain:4.1f} s before alert", fill=INK, font=f_big)
        frames.append(img)
    frames += [frames[-1]] * int(1.5 * FPS)  # hold the alert frame
    name = f"bed{bed}_{time.strftime('%Y%m%d-%H%M%S', time.localtime(alert_t))}.gif"
    path = out_dir / name
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=int(1000 / FPS), loop=0, optimize=True)
    return path


def cleanup(out_dir: Path | None = None, keep_hours: float = KEEP_HOURS) -> int:
    out_dir = out_dir or EVIDENCE_DIR
    if not out_dir.exists():
        return 0
    cutoff = time.time() - keep_hours * 3600
    n = 0
    for p in out_dir.glob("*.gif"):
        if p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)
            n += 1
    return n


def safe_path(name: str, out_dir: Path | None = None) -> Path | None:
    """Resolve a requested clip name, refusing anything but a plain .gif file name in out_dir."""
    out_dir = out_dir or EVIDENCE_DIR
    if not NAME_RE.match(name or ""):
        return None
    p = (out_dir / name).resolve()
    if p.parent != out_dir.resolve() or not p.is_file():
        return None
    return p
