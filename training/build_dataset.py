"""Build the training table from recorded sessions.

Per session: baseline = the first 2 min of calm (label 0) frames; then every frame is replayed
through the same Featurizer the live engine uses (5 s / 15 s windows, baseline z-scores,
present masks). Frames labelled "x" are dropped from the table but still feed the windows.

    python -m training.build_dataset   ->  data/models/dataset.csv
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from silentsignal.config import settings
from silentsignal.fusion.baseline import CALIBRATION_S, Baseline
from silentsignal.fusion.features import Featurizer, base_values, feature_names

OUT = settings.models_dir / "dataset.csv"


def load_session(path: Path) -> list[dict]:
    return load_session_with_baseline(path)[0]


def load_session_with_baseline(path: Path) -> tuple[list[dict], Baseline | None]:
    """Frames, plus the live baseline stored in a header line by nurse-feedback sessions."""
    frames, baseline = [], None
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "baseline" in obj and "t" not in obj:
                baseline = Baseline.from_json(json.dumps(obj["baseline"]))
                continue
            frames.append(obj)
    frames.sort(key=lambda fr: fr["t"])
    return frames, baseline


def session_baseline(frames: list[dict]) -> Baseline:
    calm = [fr for fr in frames if fr.get("label") == 0]
    if not calm:
        return Baseline.default()
    t0 = calm[0]["t"]
    vals: dict[str, list[float]] = {}
    for fr in calm:
        if fr["t"] - t0 > CALIBRATION_S:
            break
        for k, v in base_values(fr).items():
            if v is not None:
                vals.setdefault(k, []).append(v)
    return Baseline.from_values(vals, t0)


def session_rows(frames: list[dict], session: str, baseline: Baseline | None = None) -> list[dict]:
    if not frames:
        return []
    bl = baseline or session_baseline(frames)
    fz = Featurizer()
    rows = []
    person = frames[0].get("person") or session.split("_")[0]
    for fr in frames:
        fz.add(fr)
        lab = fr.get("label")
        if lab not in (0, 1, 2):
            continue
        feats = fz.compute(fr["t"], bl)
        feats.update({"label": int(lab), "person": person, "session": session, "t": fr["t"],
                      "baseline_calibrated": int(bl.calibrated)})
        rows.append(feats)
    return rows


def build(sessions_dir: Path = settings.sessions_dir) -> pd.DataFrame:
    rows = []
    for p in sorted(sessions_dir.glob("*.jsonl")):
        frames, bl = load_session_with_baseline(p)
        rows += session_rows(frames, p.stem, bl)
    cols = feature_names() + ["label", "person", "session", "t", "baseline_calibrated"]
    return pd.DataFrame(rows, columns=cols)


def main() -> None:
    settings.ensure_dirs()
    df = build()
    df.to_csv(OUT, index=False)
    if df.empty:
        print(f"no labelled frames found in {settings.sessions_dir} (record with: python -m training.record_session --person <id>)")
        return
    by = df.groupby(["person", "label"]).size().unstack(fill_value=0)
    print(f"wrote {len(df)} rows from {df['session'].nunique()} sessions, {df['person'].nunique()} people -> {OUT}")
    print("seconds per person x label (0 calm, 1 mild, 2 strong):")
    print(by.to_string())


if __name__ == "__main__":
    main()
