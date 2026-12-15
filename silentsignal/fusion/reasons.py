"""Plain-language reason tags for every score, ordered by how much each signal contributed.

e.g. ["grimace: brow lowered + eyes squeezed", "groaning 30 s", "restless", "HR 72→96 bpm"]
"""
from __future__ import annotations

from silentsignal.fusion.baseline import Baseline

ACTIVE_MIN = 0.3          # modality activation that counts as "contributing"
COMPONENT_Z = 2.0         # face component this far above baseline is named in the tag
HR_RISE_BPM = 10          # pulse tag only when HR is at least this much above baseline

FACE_PARTS = [("brow_down", "brow lowered"), ("eye_squint", "eyes squeezed"),
              ("nose_upper_lip", "nose wrinkled"), ("eye_closure", "eyes shut")]
SOUND_WORDS = {"groan": ("groaning", "MOANING"), "cry": ("crying", "CRYING"), "scream": ("screaming", "SCREAMING")}


def _dur(seconds: float) -> str:
    if seconds < 10:
        return ""
    if seconds < 120:
        return f" {int(seconds)} s"
    return f" {int(seconds // 60)} min"


def build(frame: dict, acts: dict, contrib: dict, durations: dict, baseline: Baseline) -> tuple[list[str], list[str]]:
    """Returns (reason tags, headline words) sorted by contribution."""
    items: list[tuple[float, str, str]] = []  # (weight, tag, headline word)
    face, sound, move, pulse = (frame.get(k) or {} for k in ("face", "sound", "movement", "pulse"))

    if (acts.get("face") or 0) >= ACTIVE_MIN and face.get("present"):
        parts = [name for key, name in FACE_PARTS
                 if key in baseline.stats and face.get(key) is not None and baseline.z(key, face[key]) >= COMPONENT_Z]
        tag = "grimace" + (": " + " + ".join(parts[:3]) if parts else "") + _dur(durations.get("face", 0))
        items.append((contrib.get("face", acts["face"]), tag, "GRIMACE"))

    if (acts.get("sound") or 0) >= ACTIVE_MIN and sound.get("present"):
        g = max(SOUND_WORDS, key=lambda k: sound.get(k, 0.0))
        word, head = SOUND_WORDS[g]
        items.append((contrib.get("sound", acts["sound"]), word + _dur(durations.get("sound", 0)), head))

    if (acts.get("movement") or 0) >= ACTIVE_MIN and move.get("present"):
        w = contrib.get("movement", acts["movement"])
        if move.get("restless"):
            items.append((w, "restless" + _dur(durations.get("movement", 0)), "RESTLESSNESS"))
        if move.get("hand_to_torso"):
            items.append((w * 0.9, "hand on abdomen", "HAND ON ABDOMEN"))
        if not move.get("restless") and not move.get("hand_to_torso"):
            items.append((w, "agitated movement", "MOVEMENT"))

    if acts.get("pulse") is not None and pulse.get("bpm") is not None:
        base_hr = baseline.mean("bpm")
        if base_hr is not None and pulse["bpm"] - base_hr >= HR_RISE_BPM:
            items.append((contrib.get("pulse", acts["pulse"] or 0.05), f"HR {base_hr:.0f}→{pulse['bpm']:.0f} bpm",
                          "HEART RATE UP"))

    items.sort(key=lambda x: -x[0])
    tags = [t for _, t, _ in items]
    heads: list[str] = []
    for _, _, h in items:
        if h not in heads:
            heads.append(h)
    return tags, heads


def headline(words: list[str]) -> str:
    return " + ".join(words[:3])
