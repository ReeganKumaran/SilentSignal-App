"""Alert state machine, one per bed.

NORMAL -> WATCH -> ALERT -> ESCALATED -> ACKNOWLEDGED -> RECOVERY -> NORMAL

* WATCH: score in the watch band, or the trend early warning is on.
* ALERT: score >= threshold for ALERT_SUSTAIN_S (15 s); strong_pain (high PSPI + groan) after 5 s.
  The escalation chain starts: Nurse 1 is called immediately.
* ESCALATED: no acknowledgement -> Nurse 2 (2 min) -> Guardian (4 min).
* ACKNOWLEDGED: dashboard button, Telegram button or the phone call. Chain stops.
* RECOVERY: follow usable signals for up to 30 min after acknowledgement. Cooldown: no new
  alert for 5 min after acknowledgement unless the level worsens.

step() and acknowledge() return a list of event dicts; the caller logs and acts on them.
"""
from __future__ import annotations

from uuid import uuid4

from silentsignal.alerts.escalation import EscalationChain, default_steps
from silentsignal.config import settings

NORMAL, WATCH, ALERT, ESCALATED, ACKNOWLEDGED, RECOVERY = (
    "NORMAL", "WATCH", "ALERT", "ESCALATED", "ACKNOWLEDGED", "RECOVERY")
LEVEL_RANK = {"no_signal": -1, "calm": 0, "watch": 1, "discomfort": 2, "strong_pain": 3}
WATCH_EXIT_S = 10        # calm this long before WATCH falls back to NORMAL
ACK_HOLD_S = 3           # ACKNOWLEDGED is shown briefly, then RECOVERY tracking starts
EASED_S = 60             # usable score below the watch band this long
MAX_SAMPLE_GAP_S = 3     # expected cadence is one sample per second


class AlertStateMachine:
    def __init__(self, bed: str):
        self.bed = bed
        self.state = NORMAL
        self.since = 0.0
        self.above_since: float | None = None
        self.strong_since: float | None = None
        self.calm_since: float | None = None
        self.chain: EscalationChain | None = None
        self.alert_t: float | None = None
        self.incident_id: str | None = None
        self.alert_level: str | None = None
        self.alert_reasons: list[str] = []
        self.ack_t: float | None = None
        self.ack_level: str | None = None
        self.bedside_check: dict | None = None
        self.eased_since: float | None = None
        self.early_warning_on = False
        self.last_result: dict | None = None

    # ---------- helpers ----------
    def _ev(self, t: float, type_: str, to: str | None = None, **detail) -> dict:
        r = self.last_result or {}
        ev = {"bed": self.bed, "t": t, "type": type_, "from": self.state, "to": to or self.state,
              "level": r.get("level"), "score": r.get("score"), "confidence": r.get("confidence"),
              "reasons": list(r.get("reasons", [])), "headline": r.get("headline", ""),
              "scale": (r.get("scale") or {}).get("text"), "incident_id": self.incident_id, **detail}
        if to and to != self.state:
            self.state, self.since = to, t
        return ev

    def in_cooldown(self, t: float) -> bool:
        return self.ack_t is not None and t - self.ack_t < settings.ack_cooldown_s

    @property
    def buzzer(self) -> bool:
        return self.state in (ALERT, ESCALATED)

    # ---------- main step ----------
    def step(self, result: dict) -> list[dict]:
        previous = self.last_result
        self.last_result = result
        t = float(result["t"])
        score, thr, level = result["score"], result["threshold"], result["level"]
        usable = level != "no_signal"
        rising = usable and bool(result.get("trend", {}).get("rising"))
        ev: list[dict] = []
        if previous is not None:
            was_usable = previous["level"] != "no_signal"
            if was_usable != usable:
                ev.append(self._ev(t, "signal_restored" if usable else "signal_lost"))
            if t - previous["t"] > MAX_SAMPLE_GAP_S:
                self.above_since = self.strong_since = self.calm_since = self.eased_since = None

        # sustain timers
        self.above_since = (self.above_since or t) if usable and score >= thr else None
        self.strong_since = (self.strong_since or t) if level == "strong_pain" else None
        sustained = (self.above_since is not None and t - self.above_since >= settings.alert_sustain_s) or \
                    (self.strong_since is not None and t - self.strong_since >= settings.strong_pain_sustain_s)

        # early warning marker (logged once per rise)
        if rising and not self.early_warning_on and self.state in (NORMAL, WATCH):
            eta = result["trend"].get("eta_min")
            ev.append(self._ev(t, "early_warning", eta_min=eta,
                               message=f"rising, likely to cross the threshold in ~{eta:.0f} min" if eta else "rising"))
        self.early_warning_on = rising

        if self.state in (NORMAL, WATCH):
            worse = self.ack_level is not None and LEVEL_RANK.get(level, 0) > LEVEL_RANK.get(self.ack_level, 0)
            if sustained and (not self.in_cooldown(t) or worse):
                ev += self._start_alert(t, "worse than at acknowledgement" if self.in_cooldown(t) else None)
            elif self.state == NORMAL and usable and (level == "watch" or rising or score >= thr):
                ev.append(self._ev(t, "watch", WATCH))
                self.calm_since = None
            elif self.state == WATCH:
                if level == "calm" and not rising:
                    self.calm_since = self.calm_since or t
                    if t - self.calm_since >= WATCH_EXIT_S:
                        ev.append(self._ev(t, "normal", NORMAL))
                        self.calm_since = None
                else:
                    self.calm_since = None

        elif self.state in (ALERT, ESCALATED):
            if LEVEL_RANK.get(level, 0) > LEVEL_RANK.get(self.alert_level or "calm", 0):
                self.alert_level = level
            ev += self._tick_chain(t)

        elif self.state == ACKNOWLEDGED:
            if t - self.since >= ACK_HOLD_S:
                ev.append(self._ev(t, "recovery_start", RECOVERY))
                self.eased_since = None

        elif self.state == RECOVERY:
            mins = (t - self.ack_t) / 60 if self.ack_t else 0.0
            worse = LEVEL_RANK.get(level, 0) > LEVEL_RANK.get(self.ack_level or "calm", 0)
            if usable and score < 0.6 * thr:
                self.eased_since = self.eased_since or t
            else:
                self.eased_since = None
            if self.eased_since is not None and t - self.eased_since >= EASED_S:
                eased_min = (self.eased_since - self.ack_t) / 60 if self.ack_t else 0.0
                ev.append(self._ev(t, "recovered", NORMAL, eased_after_min=round(eased_min, 1),
                                   message="Signals returned to baseline"))
            elif sustained and (worse or not self.in_cooldown(t)):
                ev.append(self._ev(t, "still_high", message="still high: re-alert", minutes_since_ack=round(mins, 1)))
                ev += self._start_alert(t, "signals still high after acknowledgement")
            elif self.ack_t is not None and t - self.ack_t >= settings.recovery_window_s:
                ev.append(self._ev(t, "recovery_window_ended", NORMAL,
                                   message=f"recovery tracking ended after {mins:.0f} min"))
        return ev

    # ---------- transitions ----------
    def _start_alert(self, t: float, why: str | None) -> list[dict]:
        r = self.last_result or {}
        starts = [x for x in (self.above_since, self.strong_since) if x is not None]
        duration = round(t - min(starts)) if starts else 0
        self.alert_t = t
        self.incident_id = uuid4().hex
        self.bedside_check = None
        self.alert_level = r.get("level")
        self.alert_reasons = list(r.get("reasons", []))
        self.chain = EscalationChain(t)
        self.ack_t = None
        self.ack_level = None
        out = [self._ev(t, "alert", ALERT, why=why, duration_s=duration)]
        out += self._tick_chain(t)
        return out

    def _tick_chain(self, t: float) -> list[dict]:
        out = []
        if not self.chain:
            return out
        for target in self.chain.due(t):
            to = ALERT if target == "nurse_1" else ESCALATED
            out.append(self._ev(t, "escalate", to, target=target,
                                minutes_since_alert=round((t - (self.alert_t or t)) / 60, 1)))
        return out

    def acknowledge(self, t: float, by: str = "nurse", channel: str = "dashboard") -> list[dict]:
        if self.state not in (ALERT, ESCALATED):
            return []
        if self.chain:
            self.chain.stop()
        self.ack_t = t
        self.ack_level = self.alert_level
        latency = t - self.alert_t if self.alert_t else None
        contacted = self.chain.contacted if self.chain else []
        return [self._ev(t, "acknowledged", ACKNOWLEDGED, by=by, channel=channel,
                         response_s=round(latency, 1) if latency is not None else None, contacted=contacted)]

    def snapshot(self, t: float) -> dict:
        return {"state": self.state, "since": self.since, "buzzer": self.buzzer,
                "incident_id": self.incident_id, "bedside_check": self.bedside_check,
                "alert_t": self.alert_t, "ack_t": self.ack_t, "cooldown": self.in_cooldown(t),
                "contacted": self.chain.contacted if self.chain else [],
                "chain": [{"target": s.target, "after_s": s.after_s}
                          for s in (self.chain.steps if self.chain else default_steps())],
                "alert_reasons": self.alert_reasons}
