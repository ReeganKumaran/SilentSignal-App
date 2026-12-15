# Setup guide

Everything needed to run SilentSignal live: camera, Raspberry Pi, phone calls, Telegram and training.
For the demo without hardware or keys, the [README](../README.md#run-it) is enough.

## Quick start (laptop, ~10 minutes)

Needs macOS or Linux, [uv](https://docs.astral.sh/uv/) (installs Python 3.11), Node 20+.

```bash
make setup                 # downloads the MediaPipe/YAMNet models, Python 3.11 venv, dashboard build
cp .env.example .env       # MOCK_APIS=1 and SIMULATE=1 by default: no keys or hardware needed
make sim                   # open http://localhost:8000
make test                  # ~5 s
```

Step-by-step start / stop instructions (and fixes for common problems) are in
[`docs/RUNNING.md`](RUNNING.md).

`make sim` runs the scripted demo patient on bed 04 (calm → rising → strong pain → you press
Acknowledge → recovery) and five simulated ward beds. Every outbound call/message is logged
instead of sent.

### Scripted Bed 04 demo (same every time, for judging)

```bash
make demo-bed04             # alert at about 36 s, three alert voices, bedside check, sensor dropout
```

Walkthrough, video and screenshots: [docs/BED04_DEMO.md](BED04_DEMO.md).

### Live mode (camera + mic + Pi)

1. macOS: **System Settings → Privacy & Security → Camera** and **Microphone**: enable your
   terminal app, then restart the terminal. Check with
   `.venv/bin/python -m silentsignal.features.face --debug` (landmark-only window; grimace and
   watch PSPI rise) and `python -m silentsignal.features.audio`.
   **Pick the right camera:** `.venv/bin/python -m silentsignal.capture.camera --list` while
   sitting in front of the laptop, then set `CAMERA_INDEX` to the index that shows
   `face=True`. OpenCV's numbering doesn't follow macOS's list: a nearby iPhone (Continuity
   Camera) can take index 0, and the MacBook camera moves to 1.
2. In `.env`: `SIMULATE=0`. `make run`, open http://localhost:8000. The first start calibrates
   a 2-minute personal baseline (keep the patient calm); **Calibrate** re-does it.
3. Pi: see [`pi/WIRING.md`](../pi/WIRING.md), then `make pi-deploy PI_HOST=<pi-ip> PI_USER=<user>`.
   No Pi yet? `make pi-fake` sends a synthetic pulse from the laptop.
4. USB webcam on the Pi instead: run the same server there with `CAMERA_INDEX` set; nothing else
   changes.

### Record and train

```bash
.venv/bin/python -m training.record_session --person p1   # hotkeys: 0 calm, 1 mild, 2 strong, x exclude, q quit
make train                                                  # dataset → LOPO training → docs/METRICS.md
```

Each team member records ≥ 5 minutes: 2 min calm first (that's the baseline), then acted
discomfort mixed with hard negatives (talking, laughing, coughing, scratching, someone walking
past). Only feature numbers are written, never images or audio. `make train` compares the
hand-weighted rule, logistic regression (default) and gradient boosting with
leave-one-person-out CV and picks the threshold with the best recall at ≤ 1 false alarm per hour
of calm data. With too little data the rule model stays active (its threshold is still tuned on
what you recorded). Restart the server to load a new model.

---

## Partner setup

### Gemini
Create a key in Google AI Studio → `GEMINI_API_KEY`. `GEMINI_MODEL` defaults to
`gemini-3.5-flash-lite` (stable, low latency; `gemini-2.5-flash` is deprecated and routes there).

### Phone calls directly through Twilio (no ElevenLabs needed)
1. In `.env`: `TWILIO_ACCOUNT_SID`, `TWILIO_TRIAL_FROM` (your Twilio number), `NURSE_1_PHONE`, `NURSE_2_PHONE`
   (`+91...`) and `MOCK_APIS=0`. Type the token with
   `python -m silentsignal.set_key TWILIO_AUTH_TOKEN` (hidden).
2. Start a tunnel to the dashboard's port and put its `https://` address in `PUBLIC_BASE_URL`, so Twilio can
   fetch the message: `cloudflared tunnel --protocol http2 --url http://localhost:8000`. Only `/webhooks/` is
   reachable through it.
3. `python -m silentsignal.integrations.twilio_call --check --test nurse_1` places one real test call.

The nurse hears the alert and presses **1** to acknowledge. A trial account only calls numbers verified with
Twilio. Once `ELEVENLABS_AGENT_ID` and the phone number ID are set as well, the ElevenLabs agent is used instead.

### Phone app (no phone network)
Open `/call` on a phone: it rings, reads the alert and acknowledges it. See [docs/PHONE_CALL.md](PHONE_CALL.md).

### ElevenLabs agent + Twilio phone call
1. **Twilio**: buy (or use the trial) number. On a trial account every callee must be a
   **Verified Caller ID** in Twilio first (Nurse 1, Nurse 2, Guardian).
2. **ElevenLabs → Agents → Phone numbers → Import number → Twilio** (account SID, auth token,
   number). Copy its **phone number ID** → `ELEVENLABS_AGENT_PHONE_NUMBER_ID`.
3. **Create an agent** → `ELEVENLABS_AGENT_ID`. Calm voice, language English (add Tamil/Hindi
   if the guardian should be spoken to in that language).
   * **First message:** `Hello {{callee}}, this is SilentSignal from the ward. Bed {{bed}} needs attention.`
   * **System prompt:**
     ```
     You are SilentSignal, an automated alert caller for a hospital ward. You are calling
     {{callee}} about bed {{bed}}. Alert: {{reason}} Level: {{level}}. Duration: {{duration}}.
     Confidence: {{confidence}}.
     Read the alert once, clearly and calmly. Then ask them to say "acknowledged" when they are
     going to the bed. When they say "acknowledged" or clearly confirm they are going, call the
     acknowledge_alert tool with bed = {{bed}}, then say "Thank you, the alert is acknowledged"
     and end the call. If they ask, repeat the alert. If they cannot go, tell them the next
     contact will be called and end the call. Never diagnose, never guess causes, never give
     medical or medication advice.
     ```
   * **Tool → Add tool → Webhook**, name `acknowledge_alert`, description "Acknowledge the
     SilentSignal alert for this bed", method **POST**, URL `<PUBLIC_BASE_URL>/webhooks/ack`,
     body parameters `bed` and `incident_id` (strings, values from the dynamic variables of the same name), header
     `x-silentsignal-token` = your `WEBHOOK_SECRET` (store it as a Secret).
4. A calm voice for spoken alerts → `ELEVENLABS_VOICE_ID`. TTS uses `eleven_multilingual_v2`
   (supports en / hi / ta).

### Tunnel (so the phone ack reaches the laptop)
```bash
brew install cloudflared
cloudflared tunnel --url http://localhost:8000      # prints https://<random>.trycloudflare.com
```
Put that URL in `PUBLIC_BASE_URL` and in the agent's webhook tool URL. Set a random
`WEBHOOK_SECRET` (e.g. `openssl rand -hex 16`); without it the ack webhook is refused when
`MOCK_APIS=0`.

### Telegram (backup channel)
Create a bot with @BotFather → `TELEGRAM_BOT_TOKEN`. Add it to the nurses' group, send a
message, open `https://api.telegram.org/bot<token>/getUpdates` and copy the chat id →
`TELEGRAM_CHAT_ID` (and `GUARDIAN_TELEGRAM_CHAT_ID` for the guardian's chat). Button presses are
read by long polling, so no webhook is needed; only the configured chat can acknowledge.

### Going live
`MOCK_APIS=0`, fill the phone numbers (E.164, e.g. `+91…`), restart. Check one real call to a
verified phone, say "acknowledged", and watch the bed move to ACKNOWLEDGED.

---

## Team: Telegram message on every push

`.github/workflows/telegram-notify.yml` posts to the team's Telegram dev group whenever anyone
pushes: branch, who pushed, each commit (short hash, first line, author), files added /
changed / removed, and a link to the diff. Setup, once, by the repo owner:

1. Create a bot with @BotFather (or reuse the alert bot) and add it to the **dev** group.
   Keep this separate from the nurses' alert chat.
2. Get the group's chat id: send a message in the group, open
   `https://api.telegram.org/bot<token>/getUpdates`, copy `chat.id` (negative for groups).
3. Store both as repository secrets (you'll be prompted to paste each value):
   ```bash
   gh secret set TELEGRAM_BOT_TOKEN
   gh secret set TELEGRAM_DEV_CHAT_ID
   ```
4. Test without pushing: `gh workflow run telegram-notify.yml`.

Teammates then pull what they see announced: `git pull --rebase`.

### Sharing updates with screenshots (`make share`)

`make share NOTE="what changed and why"` posts the commits since the last update, the
changed areas, and screenshots of the running dashboard to the dev group
(`make share-draft` builds it without sending). It sends through the bot above if it's in
`.env`; if your account can't create bots, it can post **as your own account**:

```bash
make tg-login    # API id + hash from my.telegram.org, then phone, login code, 2-step password
make tg-chats    # pick the dev group
make share NOTE="Fixed the camera index"
make tg-logout   # sign out and delete the local session
```

The login session gives full access to your Telegram account: it's kept in
`~/.config/silentsignal/` (readable only by you), never in the repo or CI. Posts are limited
to the chosen group, one every 2 minutes, and stop on Telegram's flood warnings. Automated
posting from a personal account can get it limited, so keep it to real updates.
