"""Export the training table in a format Adaption accepts (per docs.adaptionlabs.ai, checked 2026-12-13).

Adaption's AutoScientist fine-tunes LLMs (SFT/DPO) on prompt/completion rows; it does not train
tabular scikit-learn classifiers. Our real-time fusion model is therefore trained locally
(training/train.py). This exporter writes a raw-processing CSV with `instruction` / `response`
columns (Adaption: "Supported extensions: .csv, .json, .jsonl, .parquet"; raw processing maps
`prompt` and `completion` columns) so the same labelled features can be tried in Adaption as an
offline comparison. See training/train_adaption.md.

    python -m training.export_adaption  ->  data/models/adaption_dataset.csv
"""
from __future__ import annotations

import csv

import pandas as pd

from silentsignal.config import settings

DATASET = settings.models_dir / "dataset.csv"
OUT = settings.models_dir / "adaption_dataset.csv"
LABELS = {0: "calm", 1: "mild_discomfort", 2: "strong_pain"}

# compact, human-readable subset (z = standard deviations from the person's calm baseline)
FIELDS = [
    ("face pain score (PSPI) z, 5s mean", "pspi_mean5"),
    ("brow lowered z, 5s mean", "brow_down_mean5"),
    ("eyes squeezed z, 5s mean", "eye_squint_mean5"),
    ("nose wrinkle / upper lip z, 5s mean", "nose_upper_lip_mean5"),
    ("movement energy z, 15s mean", "energy_mean15"),
    ("restless (0/1)", "restless_max5"),
    ("hand on abdomen (0/1)", "hand_to_torso_max5"),
    ("groan/moan score, 5s mean", "groan_mean5"),
    ("crying score, 5s mean", "cry_mean5"),
    ("scream score, 5s mean", "scream_mean5"),
    ("speech score, 5s mean", "speech_mean5"),
    ("heart rate z, 15s mean", "bpm_mean15"),
    ("RMSSD z, 15s mean", "rmssd_ms_mean15"),
    ("face visible (fraction)", "face_present"),
    ("sound available (fraction)", "sound_present"),
    ("movement available (fraction)", "movement_present"),
    ("pulse usable (fraction)", "pulse_present"),
]
PROMPT = ("Non-verbal patient monitoring features for the last few seconds (acted data). "
          "Classify the discomfort level as exactly one of: calm, mild_discomfort, strong_pain.\n")


def row_to_prompt(r: pd.Series) -> str:
    return PROMPT + "\n".join(f"{name}: {float(r[col]):.2f}" for name, col in FIELDS)


def main() -> None:
    if not DATASET.exists():
        raise SystemExit("no dataset: run python -m training.build_dataset first")
    df = pd.read_csv(DATASET)
    if df.empty:
        raise SystemExit("dataset is empty: record sessions first")
    out = pd.DataFrame({
        "instruction": df.apply(row_to_prompt, axis=1),
        "response": df["label"].map(LABELS),
        "person": df["person"],
    })
    out.to_csv(OUT, index=False, quoting=csv.QUOTE_NONNUMERIC)
    note = " (Adaption AutoScientist needs >= 1,000 rows for most models)" if len(out) < 1000 else ""
    print(f"wrote {len(out)} rows -> {OUT}{note}")


if __name__ == "__main__":
    main()
