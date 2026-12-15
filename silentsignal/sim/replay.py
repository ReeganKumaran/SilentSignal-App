"""Replay a recorded session (feature frames JSONL) as live data, looping, re-timed to now."""
from __future__ import annotations

import json
from pathlib import Path


class ReplaySource:
    def __init__(self, path: Path | str, bed: str = "04", loop: bool = True):
        self.path = Path(path)
        self.bed = bed
        self.loop = loop
        lines = [json.loads(x) for x in self.path.read_text().splitlines() if x.strip()]
        self.frames = sorted((f for f in lines if "t" in f), key=lambda f: f["t"])  # skip header lines
        if not self.frames:
            raise ValueError(f"{path} has no frames")
        self.i = 0

    def frame(self, t: float) -> dict:
        if self.i >= len(self.frames):
            if not self.loop:
                f = dict(self.frames[-1])
                return {**f, "bed": self.bed, "t": t}
            self.i = 0
        f = dict(self.frames[self.i])
        self.i += 1
        f.pop("label", None)
        f.pop("person", None)
        f["bed"], f["t"] = self.bed, t
        return f

    def acknowledge(self, t: float) -> None:  # recorded data does not react to care
        pass

    def preview(self):
        return None
