"""Pulse Sensor Amped via ADS1115 (A0) -> BPM, RMSSD, signal quality.

DSP (PulseProcessor) is pure numpy/scipy so it is unit-tested on the laptop.
The hardware sampler (Ads1115Sampler) only imports Adafruit libraries when used on the Pi.

    python3 pulse.py          # on the Pi: prints BPM / RMSSD / quality once per second
"""
from __future__ import annotations

import collections
import time

import numpy as np
from scipy.signal import butter, find_peaks, sosfilt, sosfilt_zi

FS = 250                    # samples/s (ADS1115 data rate 250 SPS)
BAND = (0.7, 3.5)           # Hz: 42..210 bpm
REFRACTORY_S = 0.33         # max ~180 bpm
IBI_MIN, IBI_MAX = 0.33, 1.5
BPM_BEATS = 10
RMSSD_WINDOW_S = 30
MIN_AMPLITUDE_V = 0.02      # filtered peak-to-peak below this = no finger
NO_BEAT_S = 3.0
MIN_REGULARITY = 0.6        # a pulse repeats itself; finger movement and loose contact do not


class PulseProcessor:
    def __init__(self, fs: int = FS):
        self.fs = fs
        self._sos = butter(2, BAND, btype="bandpass", fs=fs, output="sos")
        self._zi = None
        self._filt = collections.deque(maxlen=int(fs * 5))
        self._times = collections.deque(maxlen=int(fs * 5))
        self._raw = collections.deque(maxlen=int(fs * 3))
        self.beats: collections.deque[float] = collections.deque(maxlen=120)
        self.ibis: collections.deque[tuple[float, float]] = collections.deque(maxlen=120)  # (t, ibi_s)
        self.rejected = collections.deque(maxlen=30)  # (t,) of rejected intervals
        self._samples_seen = 0

    def push(self, samples: np.ndarray, t_end: float) -> np.ndarray:
        """Add a block of voltage samples whose last sample was taken at t_end. Returns the band-passed block."""
        x = np.asarray(samples, dtype=np.float64)
        if x.size == 0:
            return x
        if self._zi is None:
            self._zi = sosfilt_zi(self._sos) * x[0]
        y, self._zi = sosfilt(self._sos, x, zi=self._zi)
        n = len(x)
        ts = t_end - (n - 1 - np.arange(n)) / self.fs
        self._filt.extend(y)
        self._times.extend(ts)
        self._raw.extend(x)
        self._samples_seen += n
        if self._samples_seen > self.fs * 2:  # let the filter settle
            self._detect()
        return y

    def _detect(self) -> None:
        y = np.asarray(self._filt)
        t = np.asarray(self._times)
        if len(y) < self.fs:
            return
        recent = y[-int(self.fs * 2.5):]
        amp = np.percentile(recent, 98) - np.percentile(recent, 2)
        if amp < MIN_AMPLITUDE_V:
            return
        height = np.percentile(recent, 50) + 0.3 * amp / 2
        peaks, _ = find_peaks(y, distance=int(REFRACTORY_S * self.fs), height=height, prominence=0.3 * amp)
        guard = t[-1] - 0.15  # a peak at the very end is not confirmed yet
        last = self.beats[-1] if self.beats else -1e9
        for p in peaks:
            tp = float(t[p])
            if tp <= last + REFRACTORY_S or tp > guard:
                continue
            if self.beats:
                ibi = tp - self.beats[-1]
                if IBI_MIN <= ibi <= IBI_MAX and self._plausible(ibi):
                    self.ibis.append((tp, ibi))
                elif ibi <= IBI_MAX:
                    self.rejected.append(tp)
            self.beats.append(tp)
            last = tp

    def _plausible(self, ibi: float) -> bool:
        recent = [i for _, i in list(self.ibis)[-8:]]
        if len(recent) < 3:
            return True
        med = float(np.median(recent))
        return abs(ibi - med) <= 0.3 * med

    def regularity(self) -> float:
        """How well the last 5 s match themselves one beat later (autocorrelation peak, 40-180 per minute)."""
        y = np.asarray(self._filt)[::5]
        fs = self.fs / 5
        if len(y) < 4 * fs:
            return 0.0
        y = y - y.mean()
        ac = np.correlate(y, y, "full")[len(y) - 1:]
        if ac[0] <= 0:
            return 0.0
        n = np.arange(len(y), 0, -1)
        ac = (ac / n) / (ac[0] / n[0])              # fair comparison although longer shifts overlap less
        a, b = int(fs * 60 / 180), int(fs * 60 / 40) + 1
        return float(ac[a:b].max())

    def metrics(self, now: float) -> dict:
        y = np.asarray(self._filt)
        amp = float(np.percentile(y[-int(self.fs * 2.5):], 98) - np.percentile(y[-int(self.fs * 2.5):], 2)) if len(y) > self.fs else 0.0
        last_beat = self.beats[-1] if self.beats else None
        recent = [i for tb, i in self.ibis if now - tb <= 15]
        bpm = None
        if recent:
            bpm = round(60.0 / float(np.mean(recent[-BPM_BEATS:])), 1)
        win = [i for tb, i in self.ibis if now - tb <= RMSSD_WINDOW_S]
        rmssd = None
        if len(win) >= 5:
            d = np.diff(np.array(win) * 1000.0)
            rmssd = round(float(np.sqrt(np.mean(d ** 2))), 1)

        if amp < MIN_AMPLITUDE_V or last_beat is None or now - last_beat > NO_BEAT_S:
            quality = "no_contact"
        else:
            last10 = [i for tb, i in self.ibis if now - tb <= 10]
            rej = sum(1 for tr in self.rejected if now - tr <= 10)
            cv = float(np.std(last10) / np.mean(last10)) if len(last10) >= 4 else 1.0
            quality = "good" if (len(last10) >= 4 and cv < 0.2 and rej <= 2
                                 and self.regularity() >= MIN_REGULARITY) else "noisy"
        if quality != "good":  # never show a heart rate made of noise
            bpm, rmssd = None, None
        return {"bpm": bpm, "rmssd_ms": rmssd, "quality": quality, "amplitude_v": round(amp, 3),
                "present": quality != "no_contact"}


class RawAds1115:
    """ADS1115 A0 through /dev/i2c-1 with the standard library only: nothing to install on the Pi."""

    I2C_SLAVE = 0x0703
    # start, A0 against GND, +/-4.096 V, continuous | 250 samples/s, comparator off
    CONFIG = bytes([0x01, 0b1_100_001_0, 0b101_00011])

    def __init__(self, address: int = 0x48, bus: str = "/dev/i2c-1"):
        import fcntl

        self.f = open(bus, "r+b", buffering=0)
        fcntl.ioctl(self.f, self.I2C_SLAVE, address)
        self.f.write(self.CONFIG)
        time.sleep(0.01)
        self.f.write(b"\x00")  # from now on every read returns the latest conversion

    @property
    def voltage(self) -> float:
        return int.from_bytes(self.f.read(2), "big", signed=True) * 4.096 / 32768


class Ads1115Sampler:
    """Reads the ADS1115 A0 in continuous mode at FS samples/s: Adafruit library if installed, else directly."""

    def __init__(self, fs: int = FS, address: int = 0x48):
        self.fs = fs
        try:
            import board
            from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15
        except ImportError:
            self.chan = RawAds1115(address)
            return
        i2c = board.I2C()
        self.ads = ADS1115(i2c, address=address)
        self.ads.gain = 1  # +/-4.096 V full scale (sensor runs at 3.3 V)
        self.ads.mode = ads1x15.Mode.CONTINUOUS
        self.ads.data_rate = fs
        self.chan = AnalogIn(self.ads, ads1x15.Pin.A0)
        _ = self.chan.voltage  # first read configures continuous mode

    def read_block(self, seconds: float = 0.2) -> tuple[np.ndarray, float]:
        n = int(self.fs * seconds)
        out = np.empty(n, np.float64)
        dt = 1.0 / self.fs
        nxt = time.monotonic()
        for i in range(n):
            nxt += dt
            out[i] = self.chan.voltage
            slack = nxt - time.monotonic()
            if slack > 0.0005:
                time.sleep(slack - 0.0003)
            elif slack < -5 * dt:  # fell behind (I2C hiccup): resync
                nxt = time.monotonic()
        return out, time.time()


def main() -> None:
    """python3 pulse.py        BPM / RMSSD / quality once per second
    python3 pulse.py --raw  wiring check: raw A0 voltage, swing and the real sample rate"""
    import sys

    sampler = Ads1115Sampler()
    proc = PulseProcessor()
    raw = "--raw" in sys.argv
    last, n, t0 = 0.0, 0, time.time()
    while True:
        block, t = sampler.read_block(0.2)
        proc.push(block, t)
        n += len(block)
        if t - last >= 1.0:
            if raw:
                print(f"A0 {block.mean():.3f} V  swing {block.max() - block.min():.3f} V  "
                      f"rate {n / (t - t0):.0f} samples/s   (no finger: ~1.6 V flat; finger: swing > 0.05 V)", flush=True)
                n, t0 = 0, t
            else:
                print(proc.metrics(t), flush=True)
            last = t


if __name__ == "__main__":
    main()
