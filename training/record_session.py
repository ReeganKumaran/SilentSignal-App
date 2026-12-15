"""Record a labelled training session: FEATURE FRAMES ONLY (no images, no audio).

    python -m training.record_session --person alice

Hotkeys (focus the window):  0 calm   1 mild discomfort   2 strong pain   x exclude   q quit
Writes data/sessions/<person>_<YYYYmmdd-HHMMSS>.jsonl, one line per second.

Suggested script per person (>= 5 min): 2 min calm first (the baseline), then mix acted
discomfort with the hard negatives: talking, laughing, coughing, scratching, someone walking past.

Pulse: the Pi agent keeps POSTing to http://<laptop>:SERVER_PORT/api/pulse; this tool listens
on that port while it records (do not run the main server at the same time).
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from silentsignal.config import settings
from silentsignal.features.pulse_client import PulseClient

LABEL_KEYS = {ord("0"): 0, ord("1"): 1, ord("2"): 2, ord("x"): "x"}
LABEL_TEXT = {0: "CALM", 1: "MILD DISCOMFORT", 2: "STRONG PAIN", "x": "EXCLUDED"}


def start_pulse_listener(pulse: PulseClient, port: int) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            if self.path.rstrip("/") != "/api/pulse":
                self.send_response(404)
                self.end_headers()
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            pulse.update(str(body.get("bed", settings.live_bed)), body.get("pulse", body))
            out = json.dumps({"state": "RECORDING", "level": "calm", "text": "RECORDING"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> None:
    import cv2

    from silentsignal.capture.live import LiveSource
    from silentsignal.features.face import draw_landmarks_only

    ap = argparse.ArgumentParser()
    ap.add_argument("--person", required=True, help="short id, e.g. alice (no full names needed)")
    ap.add_argument("--no-mic", action="store_true")
    args = ap.parse_args()

    settings.ensure_dirs()
    pulse = PulseClient()
    try:
        srv = start_pulse_listener(pulse, settings.server_port)
    except OSError:
        srv = None
        print(f"port {settings.server_port} busy: pulse will not be recorded (is the server running?)")
    src = LiveSource(pulse=pulse, use_mic=not args.no_mic).start()
    if src.status["camera"] != "on":
        print("WARNING: camera unavailable; face/movement will be missing from this session")

    path = settings.sessions_dir / f"{args.person}_{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    label: int | str = 0
    counts = {0: 0, 1: 0, 2: 0, "x": 0}
    next_t = time.time() + 1.0
    print(f"recording to {path}\nkeys: 0 calm, 1 mild, 2 strong, x exclude, q quit")
    with open(path, "w") as f:
        try:
            while True:
                canvas = draw_landmarks_only(src.face.landmarks if src.face else None,
                                             scores=(src.face.snapshot(time.time()) if src.face else None))
                color = {0: (60, 160, 60), 1: (0, 160, 255), 2: (31, 77, 255), "x": (128, 128, 128)}[label]
                cv2.rectangle(canvas, (0, 430), (640, 480), color, -1)
                total = sum(counts.values())
                cv2.putText(canvas, f"{LABEL_TEXT[label]}   {total // 60}:{total % 60:02d}   "
                            f"calm {counts[0]}s mild {counts[1]}s strong {counts[2]}s",
                            (12, 462), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
                cv2.imshow("SilentSignal recorder (landmarks only)", canvas)
                k = cv2.waitKey(30) & 0xFF
                if k == ord("q"):
                    break
                if k in LABEL_KEYS:
                    label = LABEL_KEYS[k]
                now = time.time()
                if now >= next_t:
                    fr = src.frame(now)
                    fr["label"] = label
                    fr["person"] = args.person
                    f.write(json.dumps(fr) + "\n")
                    f.flush()
                    counts[label] += 1
                    next_t += 1.0
                    if now - next_t > 2:
                        next_t = now + 1.0
        except KeyboardInterrupt:
            pass
        finally:
            src.stop()
            if srv:
                srv.shutdown()
            cv2.destroyAllWindows()
    print(f"saved {sum(counts.values())} frames to {path}: {counts} (vision fps ~{src.vision_fps:.1f})")
    if src.vision_fps > 0:
        rt_path = settings.models_dir / "runtime.json"
        rt = json.loads(rt_path.read_text()) if rt_path.exists() else {}
        rt["vision fps, face + pose at 640x480 (last recording)"] = round(src.vision_fps, 1)
        rt["measured at"] = datetime.now().isoformat(timespec="seconds")
        rt_path.write_text(json.dumps(rt, indent=2))


if __name__ == "__main__":
    main()
