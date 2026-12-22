# SilentSignal: Technical Specification

Pain detection for non-verbal patients from face, sound, movement and pulse, with caregiver alerts that explain themselves.
Unscripted HealthTech Buildathon, Track 03.

## 1. Goals and principles
- Detect likely discomfort in patients who cannot report pain and alert a caregiver with a clear reason.
- **Decisions are rule/model based.** Gemini writes text only; it never decides to alert and never receives media.
- **Privacy:** raw video and audio are never stored or sent. Only landmarks, numbers and labels are kept.
- The system supports a nurse. It is not a diagnostic device and is not clinically validated.

## 2. Architecture

```
Camera/Mic -> Capture -> Features -> Fusion -> State machine -> Dispatcher -> Alerts
Pi sensor ----------------^                         |              |
                                              SQLite + WebSocket hub -> React dashboard
```

| Layer | Path | Role |
|---|---|---|
| Capture | `silentsignal/capture/` | Camera (OpenCV), mic, live vision loop, ~6 fps landmark trace |
| Features | `silentsignal/features/` | face (PSPI), pose, audio (YAMNet), rPPG |
| Fusion | `silentsignal/fusion/` | featurizer, rule model, scales, engine |
| Alerts | `silentsignal/alerts/` | state machine, dispatcher, care notes, evidence replay |
| Integrations | `silentsignal/integrations/` | Gemini, ElevenLabs, Twilio, Telegram |
| Server | `silentsignal/server/` | FastAPI app, ward (multi-bed), WebSocket hub |
| Storage | `silentsignal/storage/db.py` | SQLite |
| Web | `web/src/` | React 19, Recharts 3, Vite 8 |
| Pi | `pi/` | ADS1115 pulse, OLED, gpiozero, systemd |
| Training | `training/` | dataset build, train, evaluate |

Stack: Python 3.11 (uv venv), FastAPI/uvicorn, SQLite, MediaPipe Tasks 1.4.0.

## 3. Signals

**Face.** MediaPipe Face Landmarker gives ~478 landmarks and ~52 blendshapes. Blendshapes convert to **PSPI** (brow lowering, orbital tightening, nose/lip raise, eye closure) as one face-activation value.

**Sound.** MediaPipe Audio Classifier (YAMNet), classes picked by exact name. Groups: groan/cry, speech, `labored_breathing` (Gasp, Pant, Wheeze), `sigh`. Digital silence is not treated as calm.

**Movement.** Pose Landmarker (lite): motion energy, restlessness, hand-to-torso.

**Pulse.**
- Pi: ADS1115 + pulse sensor.
- Optional contactless rPPG (`RPPG=1`): forehead/cheek ROI mean RGB, POS algorithm, 0.7-3.5 Hz band-pass, Welch peak, SNR >= 2 dB, vetoed on high movement. **Experimental, not validated on people.** Synthetic tests are within ~1 bpm.

## 4. Fusion
- Windows of 5 s and 15 s, z-scored against a **per-patient baseline** from calibration.
- `RuleModel` weights: face 0.4, sound 0.3, movement 0.2, pulse 0.1, renormalised over signals that are present.
- Pulse adds at most +0.10 and **never alerts alone**.
- Trend-based early warning.
- Threshold = model threshold + per-bed offset (false-alarm tuning, +0.03 per tap, cap +0.15).
- Optional locally trained classifier (`make train`); Adaption only fine-tunes LLMs, so it is not used.
- Calibration is rejected if the baseline looks invalid; demo and live baselines are kept apart by source tag.

## 5. Alert state machine
`NORMAL -> WATCH -> ALERT -> ESCALATED -> ACKNOWLEDGED -> RECOVERY`
- Escalation timers via `ESCALATE_*` env vars.
- Acknowledge from dashboard, phone webhook or Telegram.
- Recovery events record whether the patient settled.

## 6. Clinical scales (display only)
Auto-estimated **PAINAD**, **FLACC**, **CPOT** (`fusion/scales.py`), each item with a plain-language reason.
- Items a camera cannot judge (e.g. CPOT muscle tension) are "not assessed".
- Bands: PAINAD/FLACC 1-3 mild, 4-6 moderate, 7-10 severe; CPOT > 2 pain likely.
- With no usable signals the total is empty and the band is "not assessed", never 0 "no pain signs".
- Scales never trigger alerts. Per bed via `BED_SCALE_<id>` or `POST /api/beds/{bed}/scale`.

## 7. Care notes and feedback loop
- After acknowledging, the nurse records actions and a verdict (pain / false alarm).
- `care` table stores actions, outcome (eased or not) and time to ease.
- "What has helped" card per bed. Medication is shown as history only and never suggested.
- A false alarm raises that bed's threshold. In live mode each verdict also writes labelled feature frames to `data/sessions/feedback_*.jsonl` for training.

## 8. Evidence replay
- 25 s GIF at 5 fps (480x300) of face dots, skeleton, signal bars and score vs threshold.
- Built from landmarks only, never camera pixels. Stored in `data/evidence/`, deleted after 24 h.
- Served at `GET /api/evidence/{name}` (filename regex whitelist, resolved path check).

## 9. Integrations
- **Gemini** (`google-genai`, `gemini-3.5-flash-lite`): 4 s timeout, template fallback. Receives a whitelist of JSON keys only.
- **ElevenLabs**: Twilio outbound call (`/v1/convai/twilio/outbound-call`) and TTS (`eleven_multilingual_v2`).
- **Telegram**: bot long polling, evidence animations; dev-push GitHub Action; Telethon fallback sender.
- `MOCK_APIS=1` logs instead of calling external services.

## 10. API (main routes)
- WebSocket hub: `hello` (includes 5-min history), live bed updates. A page that stops receiving for 2 s is dropped, so it cannot hold up the others; pages reconnect after 6 s without a reading.
- `POST /api/beds/{bed}/ack` (optional `actions`, `verdict`)
- `POST /api/beds/{bed}/care`
- `POST /api/beds/{bed}/scale`
- `POST /api/summary?hours=12` (up to 168) and `GET /api/events?limit=300` (up to 5000)
- `GET /api/evidence/{name}`
- `/webhooks/*` for phone/Telegram acknowledgement

## 11. Security
- Secrets only in `.env` (git-ignored); never in code, logs or commits.
- Path traversal in the SPA route is fixed (resolve + `is_relative_to`).
- Tunnel guard middleware: requests arriving via a tunnel (cf-*, ngrok, x-forwarded-for) can reach only `/webhooks/`.
- Optional `WEBHOOK_SECRET`.
- The Telethon user session lives outside the repo (`~/.config/silentsignal/`, mode 0600).

## 12. Storage
SQLite tables: events, frames, baselines (tagged sim/live), `care`, `bed_settings`. Database closes safely on shutdown.

## 13. Raspberry Pi
ADS1115 over I2C, `luma.oled` display, `gpiozero` button/LED, systemd service. Deploy with `make pi-deploy PI_HOST=<ip> PI_USER=benx`.

## 14. Configuration (`.env`)
`SIMULATE`, `MOCK_APIS`, `CAMERA_INDEX` (falls back to 0-3), `RPPG`, `BED_SCALE_<id>`, `ESCALATE_*`, `DEMO_CALM_S`, `DEMO_RISE_S`, `SIM_SESSION`, `GUARDIAN_TELEGRAM_CHAT_ID`, `WEBHOOK_SECRET`, `TELEGRAM_DEV_*`, plus API keys. See `.env.example`.

## 15. Build, run, test
- `make setup`, `make assets`, `make sim` (demo), `make run` (live, from Terminal for camera permission), `make test`, `make train`, `make rppg-check`, `make share`.
- Tests: `make test`; also run on every push (`.github/workflows/tests.yml`). One is skipped until sessions are recorded.
- Start/stop details: `docs/RUNNING.md`.

## 16. Known limitations
- Not clinically validated; estimates prompt a nurse check.
- rPPG not validated on a real person. `RPPG` stays off by default.
- Face hidden by a mask, tube or head turn reduces face signal.
- FLACC legs score is approximated from body movement.
- Tamil and Hindi templates need a native-speaker check.
- Trend early warning can fire on a single movement jump.
