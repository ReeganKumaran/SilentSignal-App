"""Write a deterministic judge replay with a sustained sensor outage."""
import json
from itertools import cycle, islice

from generate_demo_dataset import generate
from silentsignal.config import settings


def main():
    source = list(generate())
    outage = [frame for frame in source if frame["demo"]["category"] == "All sensors unavailable"]
    calm = [frame for frame in source if frame["demo"]["category"] == "Return to baseline"][8:]
    frames = [*source[:55], *islice(cycle(outage), 70), *calm]
    destination = settings.data_dir / "demo" / "bed04.jsonl"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as output:
        for second, frame in enumerate(frames):
            output.write(json.dumps({**frame, "t": source[0]["t"] + second, "sample_second": second}) + "\n")
    print(f"Prepared {len(frames)} synthetic frames at {destination}")


if __name__ == "__main__":
    main()
