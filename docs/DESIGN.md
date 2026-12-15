# How it decides, and why

The pictures are in the [README](../README.md); this page has the exact rules.

**How it decides.** Every second each bed gets one feature frame (numbers only):

* **Face**: MediaPipe Face Landmarker blendshapes → PSPI-style action units (brow lowered AU4,
  orbital tightening AU6/7, nose wrinkle / upper lip AU9/10, sustained eye closure AU43).
* **Movement**: MediaPipe Pose motion energy (shoulder widths per second), restless (≥ 5 s),
  hand on abdomen (≥ 3 s); frame-difference fallback.
* **Sound**: YAMNet (TFLite via MediaPipe Audio) groan / moan / whimper, crying, screaming
  (classes picked by exact name from the official class map), plus loudness.
* **Pulse** (Pi): BPM and RMSSD; raises confidence, **never alerts on its own**, ignored when
  quality isn't good or the patient is moving a lot.

Features are z-scored against the patient's **personal baseline** (2-minute calibration),
fused into a 0–1 discomfort score with a level (calm / watch / discomfort / strong pain), a
confidence (how many independent signals agree) and plain **reason tags** such as
`grimace: brow lowered + eyes squeezed`, `groaning 30 s`, `restless`, `HR 72→96 bpm`.
A **trend early warning** fires when the 5-minute slope projects a threshold crossing within
10 minutes. If the patient can't be seen or heard the system says **"signal not present"**,
never "calm".

**Partner tech, and what each one does**

| Partner | Role |
|---|---|
| **Gemini** | Writes the words only: the one-line nurse alert, the guardian update in English / Tamil / Hindi, the shift handover summary. Gets whitelisted JSON (tags and numbers), never images or audio, never decides whether to alert. 4 s timeout + template fallback. |
| **ElevenLabs** | Agents + Twilio outbound **phone call** to Nurse 1 → Nurse 2 → Guardian; the nurse says "acknowledged" and the agent's webhook tool stops the chain. Multilingual **TTS** for the spoken alert on the laptop and the guardian's voice note. |
| **Adaption** | Checked against its docs: it fine-tunes LLMs on prompt/completion data, not tabular classifiers, so the real-time model trains locally. `training/export_adaption.py` writes the dataset in Adaption's CSV format for an optional offline comparison (see `training/train_adaption.md`). |

## Alert logic

`NORMAL → WATCH → ALERT → ESCALATED → ACKNOWLEDGED → RECOVERY → NORMAL`

* **ALERT** when the score is above the threshold for 15 s (`ALERT_SUSTAIN_S`); `strong_pain`
  (high PSPI + groaning together) after 5 s. Alert text + spoken alert + Telegram, and **Nurse 1
  is called** immediately.
* **A pain face is enough on its own**: a strong grimace with lowered brows reaches the threshold
  without any sound or movement, because many patients cannot make a sound. `FACE_ALERT_MIN`
  (default 0.7) sets how strong it must be; `0` turns the rule off. Smiling, squinting and
  laughing don't count, and each "false alarm" tap makes the rule stricter for that bed.
* **ESCALATED**: no acknowledgement → **Nurse 2** at 2 min, **Guardian** at 4 min (call +
  Gemini-written voice note in `GUARDIAN_LANGUAGE`).
* **Acknowledge** from the dashboard, the Telegram button, or by saying "acknowledged" on the call.
* **RECOVERY ("did the care work?")**: for 30 min after the ack, logs when the signals return to baseline
  or "still high: re-alert". 5-min cooldown after an ack unless the level gets worse.
* **Central alarm**: if the called nurse doesn't take the call, or nobody picks up within `CENTRAL_ALARM_S` (45 s),
  a siren sounds on the dashboard and the Pi buzzer starts, until someone acknowledges. Browsers allow the sound
  only after a click on the page.
* Every transition is logged in SQLite (`data/silentsignal.db`) with its reason tags.

## Decisions we made (outside the brief)

* Python 3.11 via `uv`; MediaPipe Tasks 0.10 / 1.x APIs (Face Landmarker with blendshapes, Pose
  Landmarker lite, Audio Classifier running YAMNet).
* PSPI is normalised on its native 0–16 scale (AU4/6-7/9-10 weighted 5, AU43 weighted 1).
* "ESCALATED" means the chain has gone past Nurse 1; the buzzer is on for ALERT and ESCALATED
  (the brief says "when the nurse is called").
* Pulse is ignored above movement energy 0.5; its contribution is capped at +0.10 and never
  alerts alone (rule) or is held under the threshold when no other signal is active (trained).
* Pi ↔ laptop uses one HTTP POST per second (pulse up, status back): reconnects for free, no
  extra protocol.
* Simulated ward beds never call or message anyone; a simulated nurse acknowledges their alerts.
* Webhook secret on the phone/Telegram ack endpoints because they're exposed through the tunnel.
* Guardian message templates in Tamil and Hindi are fallbacks written by us; **have a native
  speaker check them** before the demo (Gemini writes the live versions).
