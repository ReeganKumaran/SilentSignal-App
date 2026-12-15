"""Compare the contactless (camera) heart rate with the Pi finger sensor, side by side.

    make rppg-check MINUTES=3      # server must be stopped; Pi agent running; sit still, lid open, good light

Writes data/models/rppg_validation.json, which `make train` / training/evaluate.py puts into
docs/METRICS.md. Keep RPPG=0 (off) unless the error here is acceptable.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from silentsignal.config import settings  # noqa: E402
from silentsignal.features.pulse_client import PulseClient  # noqa: E402
from training.record_session import start_pulse_listener  # noqa: E402

OUT = settings.models_dir / "rppg_validation.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=3.0)
    args = ap.parse_args()

    settings.rppg = True  # force the estimator on for this check
    from silentsignal.capture.live import LiveSource

    pulse = PulseClient()
    try:
        srv = start_pulse_listener(pulse, settings.server_port)
    except OSError:
        raise SystemExit(f"port {settings.server_port} is busy: stop the SilentSignal server first")
    src = LiveSource(pulse=pulse, use_mic=False).start()
    if src.status["camera"] != "on":
        raise SystemExit("camera unavailable")
    print(f"Comparing for {args.minutes:.0f} min. Finger on the Pi sensor, face the camera, keep still.")
    pairs, cam_only, ticks = [], 0, 0
    end = time.time() + args.minutes * 60
    try:
        while time.time() < end:
            time.sleep(2)
            fr = src.frame()
            ticks += 1
            cam, pi = fr.get("pulse_cam") or {}, fr.get("pulse") or {}
            pi_ok = pi.get("present") and pi.get("quality") == "good" and pi.get("bpm")
            if cam.get("present"):
                cam_only += 1
            if pi_ok and cam.get("present"):
                pairs.append((float(pi["bpm"]), float(cam["bpm"])))
            print(f"  pi={pi.get('bpm') if pi_ok else '—':>6}  camera={cam.get('bpm') if cam.get('present') else '—':>6}"
                  f"  snr={cam.get('snr_db')}  status={src.status['camera']}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        src.stop()
        srv.shutdown()
    if len(pairs) < 10:
        raise SystemExit(f"only {len(pairs)} paired readings: not enough to judge (need >= 10). Nothing saved.")
    errs = [abs(a - b) for a, b in pairs]
    result = {
        "paired_readings": len(pairs),
        "mean_absolute_error_bpm": round(statistics.mean(errs), 1),
        "within_5_bpm": round(sum(e <= 5 for e in errs) / len(errs), 2),
        "camera_reliable_fraction": round(cam_only / max(1, ticks), 2),
        "measured_at": datetime.now().isoformat(timespec="seconds"),
        "conditions": "seated, still, indoor light (one person, team member)",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2), f"\nsaved to {OUT}; run `make train` (or python -m training.evaluate) to update METRICS.md")


if __name__ == "__main__":
    main()
