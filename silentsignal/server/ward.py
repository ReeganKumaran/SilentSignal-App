"""Ward runtime: one engine + state machine per bed, ticked once per second.

The live bed runs on the camera/mic (+ Pi pulse), or on the scripted demo patient / a recorded
session when SIMULATE=1. Other beds are simulated for the ward view and never call anyone.
"""
from __future__ import annotations

import collections
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

from silentsignal.alerts import care
from silentsignal.alerts import state_machine as sm
from silentsignal.alerts.dispatcher import Dispatcher
from silentsignal.config import settings
from silentsignal.features.pi_stream import PiStream
from silentsignal.features.pulse_client import PulseClient
from silentsignal.fusion import scales
from silentsignal.fusion.baseline import Baseline
from silentsignal.fusion.engine import BedEngine
from silentsignal.fusion.features import base_values
from silentsignal.fusion.model import load_model
from silentsignal.sim.scripted import ScriptedPatient, session
from silentsignal.sim.ward import simulated_beds
from silentsignal.storage.db import Store

log = logging.getLogger(__name__)
CLEANUP_EVERY_S = 3600

SIM_SCALES = {"01": "painad", "02": "flacc", "03": "cpot", "05": "painad", "06": "flacc"}


PHONE_PEOPLE = {"nurse_1": "Nurse 1", "nurse_2": "Nurse 2", "guardian": "Guardian"}
PHONE_STATUS = {"ringing": "{who}'s phone is ringing", "answered": "{who} answered the call",
                "declined": "{who} declined the call; the alert stays active",
                "missed": "{who} did not answer; the alert stays active"}


def default_scale(bed_id: str, simulated_ward_bed: bool) -> str:
    """BED_SCALE_<id>=painad|flacc|cpot in .env; simulated ward beds show a mix."""
    s = (os.getenv(f"BED_SCALE_{bed_id}") or "").split("#")[0].strip().lower()
    if s in scales.SCALES:
        return s
    return SIM_SCALES.get(bed_id, "painad") if simulated_ward_bed else "painad"


OLED_STATE = {sm.NORMAL: "MONITORING", sm.WATCH: "WATCHING", sm.ALERT: "NURSE CALLED",
              sm.ESCALATED: "ESCALATED", sm.ACKNOWLEDGED: "ACKNOWLEDGED", sm.RECOVERY: "RECOVERY"}


def camera_pulse(frame: dict, pi_online: bool) -> dict | None:
    """Contactless (rPPG) heart rate stands in for the finger sensor only when the Pi is offline
    and the estimate is trustworthy. Same fusion rules apply: it never alerts on its own."""
    cam = frame.get("pulse_cam") or {}
    if pi_online or not cam.get("present") or not cam.get("bpm"):
        return None
    return {"bpm": cam["bpm"], "rmssd_ms": None, "quality": "good", "present": True, "source": "camera",
            "snr_db": cam.get("snr_db")}


def synthetic_calm_baseline() -> Baseline:
    vals: dict[str, list[float]] = {}
    for f in session([("calm", 120, 0)], seed=42):
        for k, v in base_values(f).items():
            if v is not None:
                vals.setdefault(k, []).append(v)
    return Baseline.from_values(vals)


class Bed:
    def __init__(self, bed_id: str, source, engine: BedEngine, simulated: bool, live: bool):
        self.id, self.source, self.engine, self.simulated, self.live = bed_id, source, engine, simulated, live
        self.sm = sm.AlertStateMachine(bed_id)
        self.scale = default_scale(bed_id, simulated and not live)
        self.source_tag = "sim" if simulated else "live"   # care notes / settings never mix demo and live
        self.alert_event_id: int | None = None
        self.care_rows: list[dict] = []  # last care notes read from the database
        self.phone_log: set[tuple[str, str, str]] = set()  # (incident, person, status) already on the timeline
        self.alarm: dict | None = None  # central station alarm: {"since": t, "why": ...} while it sounds
        self.result: dict | None = None
        self.lock = threading.RLock()


class Ward:
    def __init__(self, store: Store, broadcast: Callable[[dict], None], speak: bool = True,
                 broadcast_latest: Callable[[str, dict], None] | None = None):
        self.store = store
        self.broadcast = broadcast
        self.broadcast_latest = broadcast_latest
        self.pulse = PulseClient()
        self.pi_stream = PiStream()  # live ADC waveform from the Pi (RAM only)
        self.dispatcher = Dispatcher(on_action=self._on_action, speak=speak, is_alert_active=self.is_alert_active,
                                     on_call=lambda *a: self.record_phone(*a, service="twilio"))
        self.beds: dict[str, Bed] = {}
        self.live_id = settings.live_bed
        self.live_source = None
        self.started_t = time.time()
        self._cleaned_t = 0.0
        # last 5 min of the live bed's score, so a freshly opened dashboard shows the chart at once
        self.history: collections.deque[dict] = collections.deque(maxlen=330)
        # live bed's per-second signal levels, for the evidence replay clip
        self.signal_trace: collections.deque[dict] = collections.deque(maxlen=60)

    # ---------- setup ----------
    def start(self) -> None:
        model = load_model()
        bed_model = model
        live_bl = None
        if settings.simulate:
            sim_path = os.getenv("SIM_SESSION", "").strip()
            if sim_path:
                from silentsignal.sim.replay import ReplaySource

                src = ReplaySource(sim_path, bed=self.live_id, loop=os.getenv("SIM_SESSION_LOOP", "1") != "0")
                log.info("SIMULATE: replaying %s on bed %s", sim_path, self.live_id)
            else:
                src = ScriptedPatient(bed=self.live_id, calm_s=float(os.getenv("DEMO_CALM_S", "40")),
                                      rise_s=float(os.getenv("DEMO_RISE_S", "60")))
                log.info("SIMULATE: scripted demo patient on bed %s", self.live_id)
            live_bl = synthetic_calm_baseline()
            demo_model = os.getenv("SYNTHETIC_MODEL_PATH", "").strip()
            if demo_model:
                bed_model = load_model(Path(demo_model))
                if bed_model.kind == "rule":
                    raise RuntimeError(f"Could not load the requested synthetic demo model: {demo_model}")
        else:
            from silentsignal.capture.live import LiveSource

            src = LiveSource(bed=self.live_id, pulse=self.pulse)
            if self.broadcast_latest is not None:  # face dots at camera speed, not once per tick
                src.on_mesh = lambda m: self.broadcast_latest("mesh", {"type": "mesh", "bed": self.live_id, **m})
                src.on_sound = lambda m: self.broadcast_latest("sound", {"type": "sound", "bed": self.live_id, **m})
            src.start()
            self.live_source = src
            stored = self.store.latest_baseline(self.live_id, source="live")
            live_bl = Baseline.from_json(stored) if stored else None
        eng = BedEngine(self.live_id, model=bed_model, baseline=live_bl)
        if live_bl is None:
            eng.start_calibration(time.time())  # calibrate on start when no stored baseline
        self.beds[self.live_id] = Bed(self.live_id, src, eng, simulated=settings.simulate, live=True)

        sim_bl = synthetic_calm_baseline()
        for bid, src in simulated_beds(self.live_id).items():
            self.beds[bid] = Bed(bid, src, BedEngine(bid, model=model, baseline=sim_bl), simulated=True, live=False)
        self.beds = dict(sorted(self.beds.items()))
        self._clean_evidence()
        for b in self.beds.values():  # sensitivity learned from earlier false-alarm feedback
            b.engine.threshold_offset = self.store.threshold_offset(b.id, b.source_tag)

    def stop(self) -> None:
        if self.live_source is not None:
            self.live_source.stop()

    def _clean_evidence(self) -> None:
        """Evidence clips are kept 24 h, also on a server that runs for days without a new alert."""
        now = time.time()
        if now - self._cleaned_t < CLEANUP_EVERY_S:
            return
        self._cleaned_t = now
        from silentsignal.alerts import evidence

        try:
            evidence.cleanup()
        except OSError as e:
            log.warning("could not delete old evidence clips: %s", e)

    # ---------- storage ----------
    # Alerting comes first: a full disk or a locked database file may cost a record, never an alert.
    def _save_event(self, ev: dict) -> int:
        try:
            return self.store.add_event(ev)
        except sqlite3.Error as e:
            log.error("event %s for bed %s was not saved: %s", ev.get("type"), ev.get("bed"), e)
            return -1

    def _save_frame(self, result: dict) -> None:
        try:
            self.store.add_frame(result)
        except sqlite3.Error as e:
            log.error("frame for bed %s was not saved: %s", result["bed"], e)

    def _save_baseline(self, bed: Bed, t: float) -> None:
        try:
            self.store.save_baseline(bed.id, t, bed.engine.baseline.to_json(), source=bed.source_tag)
        except sqlite3.Error as e:
            log.error("baseline for bed %s is in use but was not saved: %s", bed.id, e)

    def _care_rows(self, bed: Bed) -> list[dict]:
        try:
            bed.care_rows = self.store.care_rows(bed.id, bed.source_tag)
        except sqlite3.Error as e:
            log.error("care notes for bed %s could not be read, using the last ones: %s", bed.id, e)
        return bed.care_rows

    # ---------- per-second tick ----------
    def tick(self, t: float | None = None) -> dict:
        t = t or time.time()
        self._clean_evidence()
        for bed in self.beds.values():
            with bed.lock:
                frame = bed.source.frame(t)
                if bed.live and self.pulse.online(bed.id, t):
                    frame["pulse"] = self.pulse.snapshot(bed.id, t)  # real Pi pulse wins, even in SIMULATE
                elif bed.live:
                    cam = camera_pulse(frame, pi_online=False)
                    if cam:
                        frame["pulse"] = cam
                result = bed.engine.step(frame)
                bed.result = result
                cal = bed.engine.pop_calibration_result()
                if cal and cal["ok"]:
                    self._save_baseline(bed, t)
                    self._event({"bed": bed.id, "t": t, "type": "calibrated", "from": bed.sm.state,
                                 "to": bed.sm.state, "reasons": [], "frames": cal["frames"]})
                elif cal:
                    self._event({"bed": bed.id, "t": t, "type": "calibration_rejected", "from": bed.sm.state,
                                 "to": bed.sm.state, "reasons": [], "message": cal["message"]})
                result["scale"] = scales.assess(bed.scale, result, bed.sm.state, bed.sm.ack_t)
                if bed.live:
                    self.signal_trace.append({"t": t, "score": result["score"], "threshold": result["threshold"],
                                              "activations": dict(result["activations"])})
                if bed.live:
                    self._save_frame(result)
                for ev in bed.sm.step(result):
                    self._event(ev, act=bed.live)
                self._sim_nurse(bed, t)
                if bed.live:
                    self._central_alarm(bed, t)
        lr = self.beds[self.live_id].result
        if lr:
            self.history.append({"t": t, "score": lr["score"] if lr["level"] != "no_signal" else None,
                                 "threshold": lr["threshold"],
                                 "rising": bool(lr["trend"].get("rising")), "state": self.beds[self.live_id].sm.state})
        msg = {"type": "tick", "t": t, "beds": [self.summary(b.id, t) for b in self.beds.values()],
               "live": self.detail(self.live_id, t)}
        self.broadcast(msg)
        return msg

    def _sim_nurse(self, bed: Bed, t: float) -> None:
        auto = getattr(bed.source, "auto_ack", False)
        if auto and bed.sm.state in (sm.ALERT, sm.ESCALATED) and bed.sm.alert_t and \
                t - bed.sm.alert_t >= getattr(bed.source, "ack_after_s", 60):
            self.acknowledge(bed.id, by="simulated nurse", channel="simulation", t=t)

    def _event(self, ev: dict, act: bool = False) -> None:
        ev = {k: v for k, v in ev.items() if k != "frame"}
        bed = self.beds.get(ev["bed"])
        if bed and ev["type"] == "alert":
            h = care.hint(care.stats(self._care_rows(bed)))
            if h:
                ev["care_hint"] = h
        ev["simulated"] = self.beds[ev["bed"]].simulated if ev["bed"] in self.beds else False
        ev["id"] = self._save_event(ev)
        if bed:
            try:
                self._care_bookkeeping(bed, ev)
            except sqlite3.Error as e:
                log.error("care record for bed %s was not saved: %s", bed.id, e)
        self.broadcast({"type": "event", "event": ev})
        if act:
            self.dispatcher.handle(ev)
            if ev["type"] == "alert" and bed is not None and bed.live:
                trace = bed.source.trace_snapshot() if hasattr(bed.source, "trace_snapshot") else None
                self.dispatcher.evidence(ev, list(self.signal_trace), trace)

    def _care_bookkeeping(self, bed: Bed, ev: dict) -> None:
        typ = ev["type"]
        if typ == "alert":
            bed.alert_event_id = ev["id"] if ev["id"] > 0 else None  # not saved: there is nothing to add notes to
        elif typ == "acknowledged" and bed.alert_event_id is not None:
            self.store.open_care(bed.alert_event_id, bed.id, ev["t"], bed.source_tag)
        elif typ == "recovered" and bed.alert_event_id is not None:
            mins = ev.get("eased_after_min")
            self.store.care_outcome(bed.alert_event_id, True, mins * 60 if mins is not None else None)
        elif typ == "still_high" and bed.alert_event_id is not None:
            self.store.care_outcome(bed.alert_event_id, False, None)

    def _on_action(self, bed: str, action: dict) -> None:
        ev = {"bed": bed, "t": action.get("t", time.time()), "type": "action", "reasons": [], **action}
        ev["id"] = self._save_event(ev)
        self.broadcast({"type": "event", "event": ev})

    # ---------- commands ----------
    def is_alert_active(self, bed_id: str, incident_id: str) -> bool:
        bed = self.beds.get(bed_id)
        if bed is None:
            return False
        with bed.lock:
            return bed.sm.incident_id == incident_id and bed.sm.buzzer

    def acknowledge(self, bed_id: str, by: str = "nurse", channel: str = "dashboard", t: float | None = None,
                    incident_id: str | None = None, actions: list | None = None,
                    verdict: str | None = None) -> bool:
        bed = self.beds.get(bed_id)
        if not bed:
            return False
        t = t or time.time()
        with bed.lock:
            if incident_id is not None and incident_id != bed.sm.incident_id:
                return False
            evs = bed.sm.acknowledge(t, by=by, channel=channel)
            if evs:
                bed.source.acknowledge(t)
            for ev in evs:
                self._event(ev, act=bed.live)
        if evs and (actions or verdict):
            self.note_care(bed_id, actions or [], verdict)
        return bool(evs)

    def note_care(self, bed_id: str, actions: list, verdict: str | None) -> dict:
        """What the nurse did for the latest acknowledged alert, and whether it was pain."""
        bed = self.beds.get(bed_id)
        if not bed or bed.alert_event_id is None:
            return {"ok": False, "error": "no acknowledged alert on this bed yet"}
        rows = {r["alert_id"]: r for r in self.store.care_rows(bed.id, bed.source_tag)}
        row = rows.get(bed.alert_event_id)
        if row is None:
            return {"ok": False, "error": "acknowledge the alert first"}
        acts = care.clean_actions(actions)
        verdict = verdict if verdict in care.VERDICTS else None
        t = time.time()
        self.store.note_care(bed.alert_event_id, acts, verdict)
        labels = [care.ACTIONS[a] for a in acts]
        self._event({"bed": bed.id, "t": t, "type": "care_noted", "from": bed.sm.state, "to": bed.sm.state,
                     "reasons": [], "actions": acts, "verdict": verdict,
                     "message": (", ".join(labels) or "no action recorded")
                     + {"pain": " · confirmed pain", "false_alarm": " · false alarm", None: ""}[verdict]})
        first_verdict = verdict and not row.get("verdict")
        if first_verdict and verdict == "false_alarm":
            old = bed.engine.threshold
            with bed.lock:
                bed.engine.threshold_offset = care.next_offset(bed.engine.threshold_offset)
            self.store.set_threshold_offset(bed.id, bed.source_tag, bed.engine.threshold_offset)
            self._event({"bed": bed.id, "t": t, "type": "sensitivity_adjusted", "from": bed.sm.state,
                         "to": bed.sm.state, "reasons": [],
                         "message": f"alert threshold {old:.2f} → {bed.engine.threshold:.2f} after a false alarm"})
        if first_verdict and bed.live and not settings.simulate and bed.sm.alert_t:
            label = 0 if verdict == "false_alarm" else (2 if bed.sm.alert_level == "strong_pain" else 1)
            frames = self.store.frames_between(bed.id, bed.sm.alert_t - care.FEEDBACK_BEFORE_S,
                                               bed.sm.alert_t + care.FEEDBACK_AFTER_S)
            path = care.write_feedback(settings.sessions_dir, bed.id, frames, bed.engine.baseline.to_json(),
                                       label, bed.sm.alert_t)
            if path:
                self._event({"bed": bed.id, "t": t, "type": "feedback_saved", "from": bed.sm.state,
                             "to": bed.sm.state, "reasons": [],
                             "message": f"{len(frames)} s of features saved as training data ({path.name})"})
        return {"ok": True, "actions": acts, "verdict": verdict}

    def care_view(self, bed_id: str) -> dict:
        b = self.beds[bed_id]
        rows = self._care_rows(b)
        last = rows[-1] if rows else None
        return {"stats": care.stats(rows), "actions": care.ACTIONS,
                "false_alarms": sum(1 for r in rows if r["verdict"] == "false_alarm"),
                "episodes": sum(1 for r in rows if r["eased"] is not None and r["verdict"] != "false_alarm"),
                "threshold_offset": b.engine.threshold_offset,
                "last": ({"alert_id": last["alert_id"], "noted": last["noted"], "actions": last["actions"],
                          "verdict": last["verdict"]} if last and last["alert_id"] == b.alert_event_id else None)}

    def record_bedside_check(self, bed_id: str, incident_id: str, outcome: str, by: str) -> bool:
        bed = self.beds.get(bed_id)
        if bed is None:
            return False
        with bed.lock:
            state = bed.sm
            if incident_id != state.incident_id or state.ack_t is None:
                return False
            if state.bedside_check is not None:
                return state.bedside_check["outcome"] == outcome
            t = time.time()
            check = {"t": t, "outcome": outcome, "by": by}
            self._event({"bed": bed_id, "type": "bedside_check", "from": state.state, "to": state.state,
                         "incident_id": incident_id, **check})
            state.bedside_check = check
            return True

    def _central_alarm(self, bed: Bed, t: float) -> None:
        """Nobody took the call: sound the alarm at the central station until someone acknowledges.

        Starts when everyone called so far missed or declined, or nobody picked up within CENTRAL_ALARM_S, or the
        alert was escalated. A nurse who picked up gets until the next escalation step to acknowledge."""
        if not settings.central_alarm_s or not bed.sm.buzzer or bed.sm.alert_t is None:
            bed.alarm = None
            return
        if bed.alarm:
            return
        log_ = {(p, s) for i, p, s in bed.phone_log if i == bed.sm.incident_id}
        called = bed.sm.chain.contacted if bed.sm.chain else []
        missed = [p for p in called if {(p, "missed"), (p, "declined")} & log_]
        answered = [p for p in called if (p, "answered") in log_]
        if called and len(missed) == len(called) and not answered:
            why = f"{PHONE_PEOPLE[called[-1]]} did not take the call"
        elif bed.sm.state == sm.ESCALATED:
            why = "not acknowledged in time"
        elif not answered and t - bed.sm.alert_t >= settings.central_alarm_s:
            why = f"no answer for {t - bed.sm.alert_t:.0f} s"
        else:
            return
        bed.alarm = {"since": t, "why": why}
        self._event({"bed": bed.id, "t": t, "type": "central_alarm", "from": bed.sm.state, "to": bed.sm.state,
                     "reasons": [], "incident_id": bed.sm.incident_id, "message": why})

    def record_phone(self, bed_id: str, incident_id: str, person: str, status: str,
                     service: str = "phone app") -> bool:
        """Log what the phone page (or Twilio) did with a call, once per incident, person and status. Never touches the alert."""
        bed = self.beds.get(bed_id)
        if bed is None or not bed.live or person not in PHONE_PEOPLE or status not in PHONE_STATUS:
            return False
        with bed.lock:
            chain = bed.sm.chain
            if incident_id != bed.sm.incident_id or chain is None or person not in chain.contacted:
                return False
            key = (incident_id, person, status)
            if key in bed.phone_log:
                return True
            bed.phone_log = {k for k in bed.phone_log if k[0] == incident_id} | {key}
            self._on_action(bed_id, {"service": service, "action": PHONE_STATUS[status].format(who=PHONE_PEOPLE[person]),
                                     "ok": True, "person": person, "status": status, "incident_id": incident_id})
            return True

    def calibrate(self, bed_id: str) -> bool:
        bed = self.beds.get(bed_id)
        if not bed:
            return False
        with bed.lock:
            bed.engine.start_calibration(time.time())
        self._event({"bed": bed_id, "t": time.time(), "type": "calibration_started", "from": bed.sm.state,
                     "to": bed.sm.state, "reasons": []})
        return True

    def set_scale(self, bed_id: str, scale: str) -> bool:
        bed = self.beds.get(bed_id)
        if not bed or scale not in scales.SCALES:
            return False
        with bed.lock:
            bed.scale = scale
        self._event({"bed": bed_id, "t": time.time(), "type": "scale_changed", "from": bed.sm.state,
                     "to": bed.sm.state, "reasons": [], "message": f"pain scale set to {scales.TITLE[scale]}"})
        return True

    def shift_summary(self, hours: float = 12) -> dict:
        evs = [e for e in self.store.events(since=time.time() - hours * 3600, limit=5000)
               if e["type"] in ("alert", "acknowledged", "bedside_check", "recovered", "still_high", "escalate")
               and not (e["bed"] in self.beds and self.beds[e["bed"]].simulated and not self.beds[e["bed"]].live)]
        live = self.beds[self.live_id]
        care_stats = [{k: d[k] for k in ("label", "used", "eased", "median_min")}
                      for d in self.care_view(self.live_id)["stats"]]
        out = self.dispatcher.shift_summary(evs, {"bed": live.id, "what_helped": care_stats})
        out["events"] = len(evs)
        return out

    # ---------- views ----------
    def summary(self, bed_id: str, t: float | None = None) -> dict:
        t = t or time.time()
        b = self.beds[bed_id]
        r = b.result or {}
        frame = r.get("frame", {})
        if b.live:  # heartbeat: Pi silent for > PI_TIMEOUT_S (in SIMULATE the scripted pulse stands in)
            pulse_offline = not settings.simulate and not self.pulse.online(bed_id, t)
        else:
            pulse_offline = bool((frame.get("pulse") or {}).get("offline"))
        return {"bed": bed_id, "live": b.live, "simulated": b.simulated, "state": b.sm.state,
                "level": r.get("level", "no_signal"), "score": r.get("score", 0.0), "headline": r.get("headline", ""),
                "reasons": r.get("reasons", [])[:3], "confidence": r.get("confidence"),
                "rising": bool((r.get("trend") or {}).get("rising")),
                "hr": (frame.get("pulse") or {}).get("bpm"), "pulse_offline": pulse_offline,
                "no_signal": r.get("level") == "no_signal",
                "scale": {k: (r.get("scale") or {}).get(k) for k in ("name", "total", "max", "band")}
                if r.get("scale") else None}

    def detail(self, bed_id: str, t: float | None = None) -> dict:
        t = t or time.time()
        b = self.beds[bed_id]
        r = dict(b.result or {})
        frame = r.pop("frame", {}) or {}
        face, sound, move, pulse = (frame.get(k) or {} for k in ("face", "sound", "movement", "pulse"))
        r["raw"] = {
            "pspi": face.get("pspi"), "brow_down": face.get("brow_down"), "eye_squint": face.get("eye_squint"),
            "nose_upper_lip": face.get("nose_upper_lip"), "groan": sound.get("groan"), "cry": sound.get("cry"),
            "labored_breathing": sound.get("labored_breathing"),
            "scream": sound.get("scream"), "speech": sound.get("speech"), "loudness_db": sound.get("loudness_db"),
            "energy": move.get("energy"), "restless": move.get("restless"), "hand_to_torso": move.get("hand_to_torso"),
            "bpm": pulse.get("bpm"), "rmssd_ms": pulse.get("rmssd_ms"), "quality": pulse.get("quality"),
            "pulse_source": pulse.get("source", "pi" if pulse.get("present") else None),
            "cam_bpm": (frame.get("pulse_cam") or {}).get("bpm"), "cam_snr": (frame.get("pulse_cam") or {}).get("snr_db"),
            "cam_ok": bool((frame.get("pulse_cam") or {}).get("present")),
        }
        r["state"] = b.sm.snapshot(t)
        r["central_alarm"] = b.alarm if b.sm.buzzer else None  # an acknowledgement silences it at once
        r["pulse_online"] = self.pulse.online(bed_id, t)
        r["pi"] = self.pi_stream.info(bed_id, r["pulse_online"], t)
        r["simulate"] = settings.simulate
        r["mock_apis"] = settings.mock_apis
        src = b.source
        r["devices"] = getattr(src, "status", {"camera": "simulated", "mic": "simulated"})
        r["vision_fps"] = round(getattr(src, "vision_fps", 0.0), 1)
        r["preview"] = src.preview() if hasattr(src, "preview") else None
        r["care"] = self.care_view(bed_id)
        if b.simulated and frame.get("demo"):
            r["demo"] = frame["demo"]
        return r

    def pi_post(self, bed: str, body: dict, ip: str | None = None) -> dict:
        """One post from the Pi agent: pulse numbers feed fusion, the waveform goes to the dashboards."""
        pulse = body.get("pulse")
        if not isinstance(pulse, dict):  # older agents posted the numbers at the top level
            pulse = {k: v for k, v in body.items() if k not in ("bed", "wave", "sensor")}
        self.pulse.update(bed, pulse)
        msg = self.pi_stream.ingest(bed, body, ip=ip)
        if msg is not None:
            self.broadcast(msg)
        return self.pi_status(bed)

    def pi_status(self, bed_id: str) -> dict:
        b = self.beds.get(bed_id)
        if not b or not b.result:
            return {"bed": bed_id, "text": f"BED {bed_id} · STARTING", "buzzer": False}
        r = b.result
        hr = (r.get("frame", {}).get("pulse") or {}).get("bpm")
        state = OLED_STATE.get(b.sm.state, b.sm.state)
        if r.get("baseline", {}).get("calibrating"):
            state = "CALIBRATING"
        level = r.get("level", "").replace("_", " ").upper()
        return {"bed": bed_id, "state": b.sm.state, "level": level, "hr": hr, "status": state,
                "text": f"BED {bed_id} · HR {hr:.0f} · {level} · {state}" if hr else f"BED {bed_id} · {level} · {state}",
                "buzzer": bool(b.alarm and b.sm.buzzer)}  # the Pi buzzer is part of the central alarm
