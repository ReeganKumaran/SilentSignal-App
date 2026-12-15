"""Sound features: YAMNet (MediaPipe Audio Classifier, TFLite) on 0.975 s windows at 16 kHz.

Distress classes are picked by their exact display names from the official class map CSV
(data/assets/yamnet_class_map.csv), never by guessed indices.

    python -m silentsignal.features.audio --debug
"""
from __future__ import annotations

import argparse
import csv
import math
import time

import numpy as np

from silentsignal.config import settings
from silentsignal.features.common import EMA

MODEL_PATH = settings.assets_dir / "yamnet.tflite"
CLASS_MAP = settings.assets_dir / "yamnet_class_map.csv"
SAMPLE_RATE = 16000
WINDOW = 15600  # 0.975 s
DIGITAL_SILENCE_DB = -120.0  # a real mic always has a noise floor; this means muted / permission denied

# group -> exact YAMNet display names
GROUPS: dict[str, list[str]] = {
    "groan": ["Groan", "Wail, moan", "Whimper"],
    "cry": ["Crying, sobbing", "Baby cry, infant cry"],
    "scream": ["Screaming"],
    "labored_breathing": ["Gasp", "Pant", "Wheeze"],   # PAINAD "breathing" item
    "sigh": ["Sigh"],
    # context classes (hard negatives the model can learn from)
    "speech": ["Speech"],
    "laugh": ["Laughter"],
    "cough": ["Cough"],
}


def load_class_map(path=CLASS_MAP) -> list[str]:
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    names = [""] * len(rows)
    for r in rows:
        names[int(r["index"])] = r["display_name"]
    return names


def resolve_groups(names: list[str]) -> dict[str, list[int]]:
    idx = {n: i for i, n in enumerate(names)}
    out = {}
    for g, cls in GROUPS.items():
        missing = [c for c in cls if c not in idx]
        if missing:
            raise KeyError(f"YAMNet class map has no {missing}")
        out[g] = [idx[c] for c in cls]
    return out


def loudness_db(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0
    return round(20 * math.log10(rms + 1e-9), 1)


def group_scores(scores: np.ndarray, groups: dict[str, list[int]]) -> dict[str, float]:
    return {g: float(max(scores[i] for i in ids)) for g, ids in groups.items()}


class AudioAnalyzer:
    def __init__(self, tau: float = 1.0):
        from mediapipe.tasks.python import BaseOptions, audio

        opts = audio.AudioClassifierOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
            max_results=-1,
            running_mode=audio.RunningMode.AUDIO_CLIPS,
        )
        self._clf = audio.AudioClassifier.create_from_options(opts)
        self.groups = resolve_groups(load_class_map())
        self._ema = {g: EMA(tau) for g in GROUPS}
        self._db = EMA(tau)
        self._last_t: float | None = None
        self._names = load_class_map()
        self.heard: tuple[str, float] | None = None  # strongest sound class right now, for the live mic meter only

    def close(self) -> None:
        self._clf.close()

    def classify(self, x: np.ndarray) -> np.ndarray:
        from mediapipe.tasks.python.components.containers import audio_data

        res = self._clf.classify(audio_data.AudioData.create_from_array(x.astype(np.float32), SAMPLE_RATE))
        scores = np.zeros(521, np.float32)
        for c in res[0].classifications[0].categories:
            scores[c.index] = c.score
        return scores

    def process(self, x: np.ndarray, t: float) -> dict:
        if loudness_db(x[-WINDOW:]) <= DIGITAL_SILENCE_DB:
            self.lost()  # mic blocked: report "not present", never "calm"
            return {"present": False, "blocked": True}
        scores = self.classify(x[-WINDOW:])
        top = int(scores.argmax())
        self.heard = (self._names[top], round(float(scores[top]), 2))
        for g, v in group_scores(scores, self.groups).items():
            self._ema[g].update(v, t)
        self._db.update(loudness_db(x[-WINDOW:]), t)
        self._last_t = t
        return self.snapshot(t)

    def lost(self) -> None:
        """No usable sound any more: the next snapshot says "not present" at once."""
        self._last_t = None
        self.heard = None

    def snapshot(self, t: float) -> dict:
        if self._last_t is None or t - self._last_t > 3.0:
            return {"present": False}
        out = {g: round(e.value or 0.0, 3) for g, e in self._ema.items()}
        out["loudness_db"] = round(self._db.value or -90.0, 1)
        out["present"] = True
        return out


def main() -> None:
    from silentsignal.capture.mic import Mic

    ap = argparse.ArgumentParser()
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--seconds", type=float, default=0)
    args = ap.parse_args()

    mic = Mic().start()
    aa = AudioAnalyzer()
    t0 = time.time()
    n = 0
    try:
        while not (args.seconds and time.time() - t0 >= args.seconds):
            time.sleep(0.5)
            x = mic.window(WINDOW)
            if x is None:
                continue
            t1 = time.time()
            snap = aa.process(x, t1)
            n += 1
            ms = (time.time() - t1) * 1000
            if not snap.get("present"):
                print(f"[{ms:4.0f} ms] mic blocked or muted (digital silence): check macOS microphone permission", flush=True)
                continue
            bar = "#" * int(snap["groan"] * 40)
            print(f"[{ms:4.0f} ms] groan={snap['groan']:.2f} cry={snap['cry']:.2f} scream={snap['scream']:.2f} "
                  f"speech={snap['speech']:.2f} db={snap['loudness_db']:6.1f} {bar}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        mic.stop()
        aa.close()
        print(f"audio pipeline: {n} windows in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
