"""Active buzzer on GPIO17 (gpiozero; on Pi 5 / Bookworm it uses the lgpio pin factory)."""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)


class Alarm:
    def __init__(self, pin: int = 17, enabled: bool = True):
        self.buzzer = None
        self.on = False
        if not enabled:
            return
        try:
            from gpiozero import Buzzer

            # many 3-pin buzzer modules sound when the signal is LOW: BUZZER_ACTIVE_LOW=1
            self.buzzer = Buzzer(pin, active_high=os.getenv("BUZZER_ACTIVE_LOW", "0") != "1")
        except Exception as e:
            log.warning("buzzer unavailable (%s): alarm is console-only", e)

    def set(self, active: bool) -> None:
        if active == self.on:
            return
        self.on = active
        if self.buzzer is None:
            print("BUZZER", "ON (nurse called)" if active else "OFF", flush=True)
            return
        if active:
            # short double beep, then a pause: noticeable at the bedside without being harsh
            self.buzzer.beep(on_time=0.12, off_time=0.12, n=None, background=True)
        else:
            self.buzzer.off()

    def close(self) -> None:
        self.set(False)
        if self.buzzer is not None:
            self.buzzer.close()
