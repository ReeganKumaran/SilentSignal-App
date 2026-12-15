"""'What care works' for each patient, and false-alarm feedback.

After acknowledging, the nurse records what they did and whether it was pain or a false alarm.
Recovery tracking (state machine) then records whether discomfort eased and how fast, so the
ward builds up, per patient, which of its own actions helped. These are the ward's own notes,
shown as counts, never a recommendation; medication is never suggested in an alert.

False alarms nudge that bed's alert threshold up a little, and every verdict exports the
surrounding feature frames as labelled training data (features only, never media).
"""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

ACTIONS: dict[str, str] = {
    "repositioned": "Repositioned",
    "toileting": "Toileting / pad change",
    "pain_relief": "Prescribed pain relief given",
    "family": "Family at bedside",
    "suction": "Suction / airway",
    "doctor": "Called doctor",
    "other": "Other",
}
MEDICATION = {"pain_relief"}          # shown in the history card, never cited in an alert
VERDICTS = ("pain", "false_alarm")
FALSE_ALARM_STEP = 0.03
MAX_OFFSET = 0.15
FEEDBACK_BEFORE_S, FEEDBACK_AFTER_S = 45, 15


def clean_actions(actions) -> list[str]:
    seen: list[str] = []
    for a in actions or []:
        a = str(a).strip().lower()
        if a in ACTIONS and a not in seen:
            seen.append(a)
    return seen


def next_offset(current: float) -> float:
    return round(min(MAX_OFFSET, current + FALSE_ALARM_STEP), 3)


def stats(rows: list[dict]) -> list[dict]:
    """rows: {actions: [...], verdict, eased: 1|0|None, eased_after_s}. Only finished pain episodes count."""
    per: dict[str, dict] = {}
    for r in rows:
        if r.get("verdict") == "false_alarm" or r.get("eased") is None:
            continue
        for a in r.get("actions") or []:
            d = per.setdefault(a, {"action": a, "label": ACTIONS.get(a, a), "used": 0, "eased": 0, "minutes": []})
            d["used"] += 1
            if r["eased"]:
                d["eased"] += 1
                if r.get("eased_after_s") is not None:
                    d["minutes"].append(r["eased_after_s"] / 60)
    out = []
    for d in per.values():
        mins = d.pop("minutes")
        d["median_min"] = round(statistics.median(mins), 1) if mins else None
        d["medication"] = d["action"] in MEDICATION
        out.append(d)
    out.sort(key=lambda d: (-(d["eased"] / d["used"]), -d["used"], d["label"]))
    return out


def hint(st: list[dict]) -> str | None:
    """One line for the next alert: the non-medication action that most often eased this patient."""
    best = next((d for d in st if not d["medication"] and d["eased"] >= 1), None)
    if not best:
        return None
    when = f", usually within {best['median_min']:.0f} min" if best["median_min"] else ""
    return f"previously eased by: {best['label'].lower()} ({best['eased']}/{best['used']}{when})"


def write_feedback(sessions_dir: Path, bed: str, frames: list[dict], baseline_json: str | None,
                   label: int, alert_t: float) -> Path | None:
    """Save the frames around an alert as a labelled training session (0 false alarm, 1/2 pain).
    The bed's baseline goes in a header line so build_dataset z-scores them like live data."""
    if not frames:
        return None
    sessions_dir.mkdir(parents=True, exist_ok=True)
    path = sessions_dir / f"feedback_{bed}_{time.strftime('%Y%m%d-%H%M%S', time.localtime(alert_t))}.jsonl"
    with open(path, "w") as f:
        if baseline_json:
            f.write(json.dumps({"baseline": json.loads(baseline_json)}) + "\n")
        for fr in frames:
            f.write(json.dumps({**fr, "label": label, "person": "nurse-feedback"}) + "\n")
    return path
