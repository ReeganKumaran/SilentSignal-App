"""SSD1306 128x64 OLED (I2C 0x3C) status screen via luma.oled. Falls back to the console."""
from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)


class Oled:
    def __init__(self, enabled: bool = True, address: int = 0x3C, port: int = 1):
        self.device = None
        self._last = None
        if not enabled:
            return
        try:
            from luma.core.interface.serial import i2c
            from luma.oled.device import ssd1306

            self.device = ssd1306(i2c(port=port, address=address), width=128, height=64)
            self.device.contrast(255)
        except Exception as e:  # not on a Pi, or the OLED is not wired
            log.warning("OLED unavailable (%s): printing status to the console instead", e)

    def show(self, lines: list[str], invert: bool = False) -> None:
        key = (tuple(lines), invert)
        if key == self._last:
            return
        self._last = key
        if self.device is None:
            print(time.strftime("%H:%M:%S"), " | ".join(lines), flush=True)
            return
        from luma.core.render import canvas

        with canvas(self.device) as draw:
            if invert:
                draw.rectangle(self.device.bounding_box, outline="white", fill="white")
            fill = "black" if invert else "white"
            for i, text in enumerate(lines[:5]):
                draw.text((0, i * 13), text[:21], fill=fill)

    def clear(self) -> None:
        if self.device is not None:
            self.device.clear()
