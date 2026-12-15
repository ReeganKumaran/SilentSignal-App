"""Simulated ward: the other beds around the live bed (SYNTHETIC data, clearly labelled in the UI).

Simulated beds are only for the ward view. They never place calls or send messages.
"""
from __future__ import annotations

import math
import random

from silentsignal.sim.scripted import STATES, ScriptedPatient, _mix, make_frame


class CalmPatient:
    auto_ack = True       # safety net: a simulated nurse acknowledges any simulated alert
    ack_after_s = 60

    def __init__(self, bed: str, seed: int, drift: float = 0.0, period_s: float = 420):
        self.bed, self.rng, self.drift, self.period_s = bed, random.Random(seed), drift, period_s

    def frame(self, t: float) -> dict:
        # optional slow drift into the watch band and back (drift <= 0.6 stays below the alert threshold)
        w = self.drift * max(0.0, math.sin(2 * math.pi * t / self.period_s)) ** 4
        return make_frame(self.bed, t, _mix(STATES["calm"], STATES["mild"], w), self.rng)

    def acknowledge(self, t: float) -> None:
        pass

    def preview(self):
        return None


class OfflinePatient(CalmPatient):
    """Pulse sensor unplugged and patient turned away from the camera."""

    def frame(self, t: float) -> dict:
        return make_frame(self.bed, t, STATES["calm"], self.rng, face_ok=False, pulse_ok=False)


class EpisodicPatient(ScriptedPatient):
    """Has a discomfort episode every few minutes; a simulated nurse acknowledges it."""

    def __init__(self, bed: str, seed: int, every_s: float = 480, ack_after_s: float = 75):
        super().__init__(bed=bed, calm_s=every_s - 120, rise_s=50, ease_s=60, seed=seed, loop=True)
        self.ack_after_s = ack_after_s
        self.auto_ack = True


def simulated_beds(live_bed: str) -> dict:
    beds = {
        "01": CalmPatient("01", 101),
        "02": CalmPatient("02", 102, drift=0.6, period_s=300),
        "03": OfflinePatient("03", 103),
        "05": EpisodicPatient("05", 105, every_s=420),
        "06": CalmPatient("06", 106, drift=0.45, period_s=500),
    }
    beds.pop(live_bed, None)
    return beds
