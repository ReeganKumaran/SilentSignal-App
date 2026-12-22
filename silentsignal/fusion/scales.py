"""Auto-estimated clinical pain scales from SilentSignal's signals.

* PAINAD  (Pain Assessment in Advanced Dementia, 0-10): breathing, negative vocalisation,
  facial expression, body language, consolability.
* FLACC   (Face, Legs, Activity, Cry, Consolability, 0-10): non-verbal children.
* CPOT    (Critical-Care Pain Observation Tool, 0-8): facial expression, body movements,
  muscle tension, vocalisation (non-intubated version).

Each item is 0..2. Items the system cannot observe are None ("not assessed") and are left out
of the total, so a score is always "x out of what could be assessed". When nothing can be observed
the total is None and the band "not assessed", never 0 "no pain signs". This is shown to nurses
and explained; it does NOT trigger alerts (the fusion score does). Auto-estimated, for nurse
confirmation, not clinically validated.
"""
from __future__ import annotations

from silentsignal.alerts import state_machine as sm

SCALES = ("painad", "flacc", "cpot")
TITLE = {"painad": "PAINAD", "flacc": "FLACC", "cpot": "CPOT"}
FULL_MAX = {"painad": 10, "flacc": 10, "cpot": 8}

FACE_TENSE, FACE_GRIMACE = 0.15, 0.5
MOVE_TENSE, MOVE_STRONG = 0.3, 0.7
VOCAL_ON = 0.3                 # sound activation that counts as a distress vocalisation
VOCAL_REPEATED_S = 20          # vocalising this long = "repeated / steady"
BREATH_SOME, BREATH_LOUD = 0.1, 0.3
CONSOLE_FAIL_S = 300           # still distressed this long after care = "unable to console"


def _item(name: str, score: int | None, why: str) -> dict:
    return {"item": name, "score": score, "why": why}


def _face(acts: dict, frame: dict, labels: tuple[str, str, str]) -> tuple[int | None, str]:
    a = acts.get("face")
    if a is None:
        return None, "face not visible"
    f = frame.get("face") or {}
    parts = [n for k, n in (("brow_down", "brow lowered"), ("eye_squint", "eyes squeezed"),
                            ("nose_upper_lip", "nose wrinkled")) if (f.get(k) or 0) >= 0.3]
    detail = f" ({', '.join(parts)})" if parts else ""
    if a >= FACE_GRIMACE:
        return 2, labels[2] + detail
    if a >= FACE_TENSE:
        return 1, labels[1] + detail
    return 0, labels[0]


def _vocal(acts: dict, frame: dict, dur_s: float, labels: tuple[str, str, str]) -> tuple[int | None, str]:
    if acts.get("sound") is None:
        return None, "no microphone signal"
    s = frame.get("sound") or {}
    a = acts["sound"]
    loud_cry = max(s.get("cry") or 0, s.get("scream") or 0) >= VOCAL_ON
    if a >= VOCAL_ON and (dur_s >= VOCAL_REPEATED_S or loud_cry):
        return 2, labels[2] + f" ({int(dur_s)} s)"
    if a >= VOCAL_ON or (s.get("sigh") or 0) >= VOCAL_ON:
        return 1, labels[1]
    return 0, labels[0]


def _breathing(acts: dict, frame: dict) -> tuple[int | None, str]:
    if acts.get("sound") is None:
        return None, "no microphone signal"
    lb = (frame.get("sound") or {}).get("labored_breathing") or 0
    if lb >= BREATH_LOUD:
        return 2, "noisy, labored breathing (gasping / panting)"
    if lb >= BREATH_SOME:
        return 1, "occasional labored breathing"
    return 0, "breathing sounds normal"


def _movement(acts: dict, frame: dict) -> tuple[float | None, bool, bool]:
    a = acts.get("movement")
    m = frame.get("movement") or {}
    return a, bool(m.get("restless")), bool(m.get("hand_to_torso"))


def _consolability(state: str, score: float, threshold: float, ack_t: float | None, t: float,
                   others_total: int) -> tuple[int | None, str]:
    if state in (sm.ALERT, sm.ESCALATED):
        return None, "assessed after care is given"
    if state in (sm.ACKNOWLEDGED, sm.RECOVERY):
        if score < 0.6 * threshold:
            return 1, "settling after care (reassured)"
        if ack_t is not None and t - ack_t >= CONSOLE_FAIL_S:
            return 2, f"still distressed {int((t - ack_t) / 60)} min after care"
        return None, "assessing response to care"
    if others_total == 0:
        return 0, "no need to console"
    return None, "not assessed until care is given"


def _band(scale: str, total: int) -> str:
    if scale == "cpot":
        return "pain likely" if total > 2 else "pain unlikely"
    if total == 0:
        return "no pain signs"
    if total <= 3:
        return "mild"
    if total <= 6:
        return "moderate"
    return "severe"


def assess(scale: str, result: dict, state: str, ack_t: float | None) -> dict:
    """Score `scale` for one engine result. `state`/`ack_t` come from the bed's state machine."""
    scale = scale if scale in SCALES else "painad"
    frame = result.get("frame") or {}
    acts = result.get("activations") or {}
    dur = result.get("durations") or {}
    t = float(result.get("t") or 0)
    items: list[dict] = []

    if scale == "painad":
        items.append(_item("Breathing", *_breathing(acts, frame)))
        items.append(_item("Negative vocalisation", *_vocal(acts, frame, dur.get("sound", 0),
                           ("none", "occasional moan or groan", "repeated groaning / crying"))))
        items.append(_item("Facial expression", *_face(acts, frame,
                           ("relaxed / inexpressive", "sad, frightened, frown", "facial grimacing"))))
        a, restless, guard = _movement(acts, frame)
        if a is None:
            items.append(_item("Body language", None, "body not visible"))
        elif (guard and restless) or a >= MOVE_STRONG:
            items.append(_item("Body language", 2, "rigid / guarding / pulling away"
                               + (" (hand on abdomen)" if guard else "")))
        elif restless or guard or a >= MOVE_TENSE:
            items.append(_item("Body language", 1, "tense, fidgeting" + (" (hand on abdomen)" if guard else "")))
        else:
            items.append(_item("Body language", 0, "relaxed"))
    elif scale == "flacc":
        items.append(_item("Face", *_face(acts, frame,
                           ("no particular expression", "occasional grimace or frown", "frequent grimace, clenched jaw"))))
        a, restless, guard = _movement(acts, frame)
        if a is None:
            items += [_item("Legs", None, "body not visible"), _item("Activity", None, "body not visible")]
        else:
            legs = 2 if a >= MOVE_STRONG else 1 if (restless or a >= MOVE_TENSE) else 0
            items.append(_item("Legs", legs, ["relaxed", "uneasy, restless, tense", "kicking or legs drawn up"][legs]
                               + " (approximated from body movement)"))
            act = 2 if (a >= MOVE_STRONG and restless) else 1 if (restless or guard or a >= MOVE_TENSE) else 0
            items.append(_item("Activity", act, ["lying quietly", "squirming, shifting, tense",
                                                 "arched, rigid or jerking"][act]))
        items.append(_item("Cry", *_vocal(acts, frame, dur.get("sound", 0),
                           ("no cry", "moans or whimpers", "crying steadily, screams or sobs"))))
    else:  # cpot
        items.append(_item("Facial expression", *_face(acts, frame, ("relaxed", "tense (frowning)", "grimacing"))))
        a, restless, guard = _movement(acts, frame)
        if a is None:
            items.append(_item("Body movements", None, "body not visible"))
        elif restless and a >= 0.5:
            items.append(_item("Body movements", 2, "restlessness / agitation"))
        elif guard or restless or a >= MOVE_TENSE:
            items.append(_item("Body movements", 1, "protection (touching the painful area)" if guard
                               else "slow, cautious movements"))
        else:
            items.append(_item("Body movements", 0, "absence of movements"))
        items.append(_item("Muscle tension", None, "not assessable by camera (needs passive limb movement)"))
        items.append(_item("Vocalisation", *_vocal(acts, frame, dur.get("sound", 0),
                           ("normal tone or no sound", "sighing, moaning", "crying out, sobbing"))))

    observed = any(i["score"] is not None for i in items)
    if scale in ("painad", "flacc") and not observed:
        items.append(_item("Consolability", None, "no signals to judge it by"))
    elif scale in ("painad", "flacc"):
        others = sum(i["score"] or 0 for i in items)
        items.append(_item("Consolability", *_consolability(state, result.get("score", 0.0),
                                                            result.get("threshold", 0.45), ack_t, t, others)))

    scored = [i for i in items if i["score"] is not None]
    total = sum(i["score"] for i in scored) if observed else None
    out = {"scale": scale, "name": TITLE[scale], "total": total, "max": FULL_MAX[scale],
           "max_assessed": 2 * len(scored), "assessed": len(scored), "of": len(items),
           "band": _band(scale, total) if observed else "not assessed", "items": items}
    if not observed:
        out["text"] = f"{TITLE[scale]} not assessed (no signals)"
        return out
    out["text"] = (f"{TITLE[scale]} {total}/{FULL_MAX[scale]} ({out['band']}, auto"
                   + (f", {len(items) - len(scored)} item(s) not assessed" if len(scored) < len(items) else "")
                   + ")")
    return out
