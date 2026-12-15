# Privacy

SilentSignal is designed so that nothing that could identify a patient's face or voice ever
leaves the camera/microphone loop on the laptop.

## What is processed, and where

| Data | Where it lives | Stored? | Leaves the laptop? |
|---|---|---|---|
| Camera frames | RAM only, on the laptop, while MediaPipe runs | **Never** | **Never** |
| Microphone audio | 3-second RAM ring buffer, on the laptop, while YAMNet runs | **Never** | **Never** |
| Face landmarks | RAM; a sparse dot pattern is sent to the dashboard preview (no image) | No | Only to the local dashboard |
| Evidence replay clip (GIF of face-mesh dots, body landmarks and signal levels for the 25 s before an alert; no pixels from the camera) | `data/evidence/`, deleted after 24 h | Yes (local, 24 h) | To the care-team Telegram chat with the alert |
| Feature frames (numbers: PSPI, energy, groan score, BPM…) | SQLite `data/silentsignal.db`, session `.jsonl` files | Yes (local) | No |
| Events and reason tags ("grimace", "groaning 30 s") | SQLite | Yes (local) | Yes: to Gemini, ElevenLabs (call script), Telegram |
| Pulse (BPM, RMSSD, quality) | Pi → laptop over the local network | Yes (local) | Only as tags/numbers in alerts |

## Network exposure

Through the webhook tunnel (cloudflared / ngrok), the server only answers `/webhooks/...`; every
other path returns 403 and the live WebSocket refuses the connection, so the dashboard, API and
evidence clips are never public. The webhook paths require `WEBHOOK_SECRET`.

The server listens on `SERVER_HOST` (default `127.0.0.1`: this laptop only). A Raspberry Pi can only
send its readings when you set `SERVER_HOST=0.0.0.0`, and then anyone on the same Wi-Fi can open the
dashboard: use a private network or hotspot. Before any pilot with sensitive data, add

## Partners

* **Gemini** receives a whitelisted JSON object: bed number, level, confidence, score, reason
  tags, durations and times. Never images, video or audio, never names. It only writes text; it
  never decides whether to alert. See `silentsignal/integrations/gemini.py` (`event_payload`).
* **ElevenLabs** receives the alert sentence and bed number as call variables, the phone number
  to ring, and text to turn into speech (alert lines and guardian updates). No patient audio is
  sent: it only speaks.
* **Twilio** (direct calls) receives the phone number to ring, the alert sentence with the bed number, and the
  key the nurse presses. No patient audio is sent.
* **Telegram** receives the alert sentence, acknowledgement and recovery messages, and the
  guardian's voice note (the generated speech, not patient audio).
* **Adaption** (optional, offline): only the feature table (numbers + labels), and only if the
  team chooses to run the comparison.

## Names and identity

The system knows beds, not people. Training sessions are labelled with short ids chosen by
the team (e.g. `p1`), not full names. Messages to guardians say "your family member in bed 04".

## Training data and consent

All training data comes from team members acting discomfort, recorded with their consent.
Session files contain feature numbers and labels only. They are git-ignored and can be deleted
at any time (`data/sessions/`).

## Secrets

API keys, phone numbers and the webhook secret live in `.env`, which is git-ignored. They're
never written to code, logs or commits (phone numbers are masked in logs). The tunnel-exposed
webhooks require `WEBHOOK_SECRET`.
