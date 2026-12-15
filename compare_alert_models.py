"""Compare two fixed scorers using SilentSignal's offline alert state machine."""
import argparse
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from silentsignal.alerts.state_machine import AlertStateMachine
from silentsignal.fusion.baseline import Baseline
from silentsignal.fusion.engine import BedEngine
from silentsignal.fusion.model import RuleModel, TrainedModel, load_model


def load_session(path):
    frames = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    times = [float(frame["t"]) for frame in frames]
    if not times or not all(math.isfinite(t) for t in times):
        raise ValueError(f"{path.name} needs finite timestamps")
    if any(not .95 <= b - a <= 1.05 for a, b in zip(times, times[1:])):
        raise ValueError(f"{path.name} must contain contiguous one-second frames; split recording gaps into sessions")
    for frame, t in zip(frames, times):
        frame["t"] = t - times[0] + 1000
        if frame.get("label") not in (None, "x", 0, 1, 2):
            raise ValueError(f"{path.name} contains an unsupported reference label")
    return frames


def replay(frames, model, ack_seconds):
    engine = BedEngine("evaluation", model=model, baseline=Baseline.default())
    machine = AlertStateMachine("evaluation")
    counts = Counter()
    delays = []
    episode_start = None
    detected = False
    for frame in frames:
        label = frame.get("label")
        positive = label in (1, 2)
        t = frame["t"]
        if positive and episode_start is None:
            episode_start, detected = t, False
            counts["reference_episodes"] += 1
        if not positive:
            episode_start = None
        if label == 0:
            counts["negative_seconds"] += 1
        for event in machine.step(engine.step(frame)):
            if event["type"] != "alert":
                continue
            if positive:
                counts["confirmed_alerts"] += 1
                if not detected:
                    counts["detected_episodes"] += 1
                    delays.append(t - episode_start)
                    detected = True
            else:
                key = "false_alerts" if label == 0 else "unscored_alerts"
                counts[key] += 1
        if machine.buzzer and t - machine.alert_t >= ack_seconds:
            machine.acknowledge(t, by="offline replay")
    return counts, delays


def compare(sessions, model, ack_seconds):
    counts = Counter()
    delays = []
    for frames in sessions:
        result, session_delays = replay(frames, model, ack_seconds)
        counts.update(result)
        delays.extend(session_delays)
    true = counts["confirmed_alerts"]
    false = counts["false_alerts"]
    episodes = counts["reference_episodes"]
    hours = counts["negative_seconds"] / 3600
    return {
        "threshold": model.threshold,
        "alerts": true + false + counts["unscored_alerts"],
        "confirmed_alerts": true,
        "false_alerts": false,
        "unscored_alerts": counts["unscored_alerts"],
        "alert_precision": true / (true + false) if true + false else None,
        "episodes": episodes,
        "episodes_detected": counts["detected_episodes"],
        "episode_recall": counts["detected_episodes"] / episodes if episodes else None,
        "false_alerts_per_negative_hour": false / hours if hours else None,
        "negative_hours": hours,
        "median_seconds_to_alert": median(delays) if delays else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trained-model", type=Path, required=True, help="Trusted local SilentSignal joblib model")
    parser.add_argument("--ack-seconds", type=float, default=10)
    parser.add_argument("session", type=Path, nargs="+", help="One labeled feature JSONL file per continuous session")
    args = parser.parse_args()
    if not math.isfinite(args.ack_seconds) or args.ack_seconds < 0:
        parser.error("--ack-seconds must be finite and nonnegative")
    trained = load_model(args.trained_model)
    if not isinstance(trained, TrainedModel):
        parser.exit(2, "The trained artifact did not load. Comparison stopped.\n")
    sessions = [load_session(path) for path in args.session]
    print(json.dumps({
        "sessions": len(sessions),
        "frames": sum(len(frames) for frames in sessions),
        "baseline": "shared default baseline",
        "acknowledgement_seconds": args.ack_seconds,
        "alert_match": "known reference label at alert time; no post-episode grace period",
        "rule": compare(sessions, RuleModel(), args.ack_seconds),
        "trained": {"kind": trained.kind, **compare(sessions, trained, args.ack_seconds)},
    }, indent=2))


if __name__ == "__main__":
    main()
