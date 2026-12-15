# Running and stopping SilentSignal by hand

All commands run from the project folder:

```bash
cd ~/Project/SilentSignal
```

> **Use the macOS Terminal app** (or VS Code's terminal) for live mode. Those have camera and
> microphone permission. Other terminals (e.g. Termius) can't use the camera, and SilentSignal
> will report "signal not present".

---

## 1. Start the server

Pick **one** mode. The dashboard is always at **http://localhost:8000**.

| Mode | Command | Uses | Phone calls / messages |
|---|---|---|---|
| **Demo** (no hardware) | `make sim` | Scripted patient on bed 04 + simulated ward | Logged only (mock) |
| **Live** (camera + mic) | `SIMULATE=0 make run` | Your MacBook camera and mic, Pi pulse if running | Logged only, unless `MOCK_APIS=0` in `.env` |
| **Live, real calls** | `SIMULATE=0 MOCK_APIS=0 make run` | As above | **Real** ElevenLabs calls + Telegram (needs keys in `.env`) |
| **As `.env` says** | `make run` | Whatever `SIMULATE` / `MOCK_APIS` are set to in `.env` | As `.env` says |

The server is ready when the terminal prints a line like:

```
... INFO silentsignal: ward ready: beds ['01', '02', '03', '04', '05', '06'], live bed 04, simulate=False, ...
```

Then open the dashboard:

```bash
open http://localhost:8000                       # default browser
open -a "Microsoft Edge" http://localhost:8000   # Edge
```

**Live mode, first start:** if this bed has no saved baseline, it records a 2-minute calm
baseline first. Sit still and relaxed in front of the camera until the dashboard header says
**personal baseline**. Press **Calibrate** to redo it any time.

### Check it's running

```bash
curl -s localhost:8000/api/health
# {"ok":true,"simulate":false,"mock_apis":true,"beds":["01",...]}
```

### Run on a different port

```bash
SERVER_PORT=8080 make sim         # then open http://localhost:8080
```

---

## 2. Stop the server

### If it's running in your terminal window

Click that terminal and press **Ctrl + C**. It shuts down cleanly and releases the camera and
microphone.

### If it's running in the background (or you closed the window)

1. See what is using port 8000:
   ```bash
   lsof -nP -iTCP:8000 -sTCP:LISTEN
   ```
   You should see a `python` process. Note its **PID** (second column).
2. Stop it:
   ```bash
   kill <PID>
   ```
3. Check it's gone (no output = stopped):
   ```bash
   lsof -nP -iTCP:8000 -sTCP:LISTEN
   ```
4. Only if it refuses to stop after a few seconds: `kill -9 <PID>`.

The dashboard tab then shows **CONNECTING TO SILENTSIGNAL SERVER…** until you start the server
again; it reconnects by itself.

---

## 3. Common problems

| Problem | Fix |
|---|---|
| `address already in use` on start | A server is already running: stop it (section 2), or use another port (`SERVER_PORT=8080`). |
| Patient view says **NO FACE IN VIEW** while you're in front of it | Wrong camera, usually an iPhone (Continuity Camera) took over. Stop the server, run `.venv/bin/python -m silentsignal.capture.camera --list`, set `CAMERA_INDEX` in `.env` to the index with `face=True`, start again. |
| Dashboard says **CAMERA UNAVAILABLE** / mic **blocked** | Terminal has no permission: System Settings → Privacy & Security → Camera / Microphone → enable your terminal app, restart it. |
| http://localhost:8000 shows `dashboard not built` | `make web-build`, then restart the server (`make run` / `make sim` normally build it on first use). |
| Pulse shows **offline** | The Pi agent isn't sending (section 4). Everything else keeps working. |

---

## 4. Raspberry Pi bedside agent (optional)

The Pi sends pulse once per second and shows the status on its OLED. The demo server binds to loopback. For a separate Pi bench test with synthetic or volunteer data on an isolated LAN, bind explicitly to the laptop’s LAN interface. Keep external notifications mocked.

**Installed as a service** (`make pi-deploy`): it starts on boot. On the Pi:

```bash
sudo systemctl stop silentsignal-pi       # stop
sudo systemctl start silentsignal-pi      # start
systemctl status silentsignal-pi --no-pager | head -5
journalctl -u silentsignal-pi -f          # live log (Ctrl + C to leave)
```

**By hand** (on the Pi; replace with the laptop's IP on the same Wi-Fi):

```bash
cd ~/silentsignal-pi
LAPTOP_URL=http://<laptop-ip>:8000 .venv/bin/python agent.py           # real sensor
LAPTOP_URL=http://<laptop-ip>:8000 .venv/bin/python agent.py --fake    # synthetic pulse, no sensor
```

Stop it with **Ctrl + C**.

**From the laptop without a Pi** (synthetic pulse, server must be running): `make pi-fake`,
stop with Ctrl + C.

---

## 5. Dashboard development server (only when editing the web UI)

```bash
make web          # hot-reloading dashboard at http://localhost:5173 (talks to the server on :8000)
```

Stop it with **Ctrl + C**. Run `make web-build` afterwards so `make run` / `make sim` serve your
changes on port 8000.
