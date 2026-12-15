"""Build a reproducible feature-only dataset for the SilentSignal dashboard demo."""
import csv
import argparse
import json
import random
from pathlib import Path

from silentsignal.sim.scripted import STATES, _mix, make_frame


# title, seconds, expression, reference label, starting profile, feature overrides, missing channels
SCENARIOS = [
    ("Calm baseline", 12, "Neutral", 0, "calm", {}, ()),
    ("Gradual discomfort", 20, "Mild frown", 1, "mild", {}, ()),
    ("Combined distress", 35, "Grimace", 2, "strong", {}, ()),
    ("Return to baseline", 75, "Neutral", 0, "calm", {}, ()),
    ("Speaking", 25, "Speaking", 0, "talking", {}, ()),
    ("Smile and laugh", 24, "Smile", 0, "calm", {"speech": .2, "db": -32}, ()),
    ("Coughing", 24, "Neutral", 0, "calm", {"db": -39}, ()),
    ("Facial tension only", 28, "Frown", 1, "calm", {"pspi": .4, "brow": .62, "squint": .46, "nose": .27}, ()),
    ("Groaning only", 28, "Neutral", 1, "calm", {"groan": .55, "db": -30}, ()),
    ("Crying", 28, "Tearful frown", 1, "mild", {"groan": .04, "cry": .62, "db": -26}, ()),
    ("Screaming and agitation", 28, "Eyes squeezed", 2, "strong", {"groan": .09, "scream": .75, "db": -19}, ()),
    ("Restless movement", 28, "Neutral", 1, "calm", {"energy": .75, "restless": True}, ()),
    ("Hand held to abdomen", 28, "Mild frown", 1, "mild", {"energy": .18, "hand": True, "groan": .02}, ()),
    ("Elevated pulse alone", 28, "Neutral", 0, "calm", {"bpm": 108, "rmssd": 20}, ()),
    ("Unreliable pulse", 22, "Neutral", 0, "calm", {"bpm": 120}, ()),
    ("Face out of view", 22, "Out of view", "x", "calm", {}, ("face",)),
    ("Microphone dropout", 22, "Neutral", "x", "calm", {}, ("sound",)),
    ("All sensors unavailable", 22, "Out of view", "x", "calm", {}, ("face", "movement", "sound", "pulse")),
    ("Signals restored", 28, "Neutral", 0, "calm", {}, ()),
]


def generate(seed=20261214, person="synthetic-demo-04", noise=1.0, intensity=1.0):
    rng = random.Random(seed)
    previous = STATES["calm"]
    last_expression = "Neutral"
    elapsed = 0
    for category, seconds, expression, label, preset, overrides, missing in SCENARIOS:
        target = _mix(STATES["calm"], {**STATES[preset], **overrides}, intensity)
        for i in range(seconds):
            transition = 18 if category == "Gradual discomfort" else 6
            profile = _mix(previous, target, min(1, (i + 1) / transition))
            frame = make_frame(
                "04", 1_800_000_000 + elapsed, profile, rng,
                face_ok="face" not in missing, move_ok="movement" not in missing,
                sound_ok="sound" not in missing, pulse_ok="pulse" not in missing, noise=noise,
            )
            if category == "Smile and laugh":
                frame["sound"]["laugh"] = round(.55 + .3 * rng.random(), 3)
            if category == "Coughing" and i % 4 < 2:
                frame["sound"]["cough"] = round(.6 + .3 * rng.random(), 3)
            if category == "Unreliable pulse":
                frame["pulse"]["quality"] = "poor"
            if expression == "Eyes squeezed":
                frame["face"]["eye_closure"] = round(.72 + .24 * rng.random(), 3)
            shown_expression = expression
            if i < transition // 2 and "face" not in missing and last_expression != "Out of view":
                shown_expression = last_expression
            frame.update(label=label, person=person, sample_second=elapsed,
                         demo={"category": category, "face_expression": shown_expression})
            yield frame
            elapsed += 1
        previous, last_expression = target, expression


def flatten(frame):
    row = {key: frame[key] for key in ("sample_second", "t", "bed", "person", "label")}
    row.update(frame["demo"])
    for channel in ("face", "movement", "sound", "pulse"):
        row.update({f"{channel}_{key}": value for key, value in frame[channel].items()})
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "data" / "demo")
    destination = parser.parse_args().output_dir
    destination.mkdir(parents=True, exist_ok=True)
    frames = list(generate())
    jsonl = destination / "SilentSignal-Synthetic-Dataset.jsonl"
    with jsonl.open("w", encoding="utf-8", newline="\n") as stream:
        for frame in frames:
            stream.write(json.dumps(frame, allow_nan=False, separators=(",", ":")) + "\n")
    rows = [flatten(frame) for frame in frames]
    fields = dict.fromkeys(key for row in rows for key in row)
    with jsonl.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(frames)} timestamped frames across {len(SCENARIOS)} categories")
