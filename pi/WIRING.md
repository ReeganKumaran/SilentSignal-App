# Bedside unit wiring (Raspberry Pi 5)

All three I2C/GPIO parts run from the Pi's **3.3 V** rail. Pin numbers are the physical
header pins.

| Part | Pin on part | Pi pin |
|---|---|---|
| **ADS1115 ADC** (I2C 0x48) | VDD | 3.3 V (pin 1) |
| | GND | GND (pin 6) |
| | SDA | GPIO2 / SDA (pin 3) |
| | SCL | GPIO3 / SCL (pin 5) |
| | ADDR | GND (keeps address 0x48) |
| **Pulse Sensor Amped** | + (red) | 3.3 V (pin 1 or 17) |
| | − (black) | GND (pin 9) |
| | S (purple) | **ADS1115 A0** (not the Pi: the Pi has no analog input) |
| **SSD1306 OLED 128×64** (I2C 0x3C) | VCC | 3.3 V (pin 17) |
| | GND | GND (pin 14) |
| | SDA | GPIO2 / SDA (pin 3), shared bus |
| | SCL | GPIO3 / SCL (pin 5), shared bus |
| **Active buzzer module** | signal (I/O) | GPIO17 (pin 11) |
| | + / VCC | 3.3 V or 5 V, as the module's label says |
| | − / GND | GND (pin 20) |

Use a small breadboard rail for the shared 3.3 V / GND / SDA / SCL lines.

## Enable and check I2C

```bash
sudo raspi-config nonint do_i2c 0     # or: raspi-config > Interface Options > I2C > Enable
sudo reboot
sudo apt install -y i2c-tools
i2cdetect -y 1                         # expect 48 (ADS1115) and 3c (OLED)
```

If one address is missing, check that part's SDA/SCL (often swapped) and its power.

## Install and run

From the laptop (Pi and laptop on the **same Wi-Fi**; defaults to `benx@benx.local`):

```bash
ssh-copy-id benx@benx.local      # once: lets the laptop log in without typing the password
make pi-deploy                   # copies pi/, creates the venv, installs and starts the service
make pi-logs                     # follow the agent's log
make pi-url                      # after the laptop changes Wi-Fi: point the Pi at the laptop's new IP
```

If `benx.local` does not resolve (some venue Wi-Fi blocks it), use the IP: on the Pi run `hostname -I`,
then `make pi-deploy PI_HOST=<that ip>`.

The laptop must listen on the network: set `SERVER_HOST=0.0.0.0` in its `.env` and restart the server.

Then open the dashboard: the **BEDSIDE SENSOR · LIVE PULSE** panel draws the pulse waveform from the
ADC as it arrives (50 samples/s, delayed ~1 s for smooth scrolling), with heart rate, HRV, signal
quality, the ADC's real sample rate and the sensor voltage. The waveform is sent as numbers only and is
kept in memory for 12 s; it is never written to the database.

Or by hand on the Pi:

```bash
sudo apt install -y python3-venv python3-numpy python3-scipy python3-lgpio i2c-tools
cd ~/silentsignal-pi
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
echo "LAPTOP_URL=http://<laptop-ip>:8000" > .env
echo "BED=04" >> .env
.venv/bin/python pulse.py --raw  # wiring check: ~1.6 V flat without a finger, swing > 0.05 V with one, ~250 samples/s
.venv/bin/python pulse.py        # finger on the sensor: BPM within ~10 s, quality "good"
.venv/bin/python agent.py        # posts to the laptop, OLED shows status
sudo cp silentsignal-pi.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now silentsignal-pi
journalctl -u silentsignal-pi -f
```

Test without any sensors: `.venv/bin/python agent.py --fake` (synthetic pulse).

## Tips for a clean pulse

- Light, steady finger pressure; press too hard and the pulse disappears.
- Keep the hand still and the sensor out of direct light (the dashboard drops pulse when the
  patient moves a lot or quality is not "good").
- The Pulse Sensor Amped is hobby-grade: SilentSignal uses it for trends and confidence only.
  It never triggers an alert on its own.
