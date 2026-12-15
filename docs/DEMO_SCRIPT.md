# 3-minute live demo

**Cast:** *Presenter* (talks), *Patient* (team member in a chair in front of the laptop, finger
on the pulse sensor), *Nurse* (team member holding the verified phone).

## Before you go on (T-15 min)

- [ ] Laptop on power, Do Not Disturb on, volume up, same Wi-Fi/hotspot as the Pi.
- [ ] Pi powered; OLED shows `BED 04 · … · MONITORING` (else `journalctl -u silentsignal-pi -f`).
- [ ] `cloudflared tunnel --url http://localhost:8000` running; URL in `.env` `PUBLIC_BASE_URL`
      and in the ElevenLabs agent tool.
- [ ] `.env` for the stage: `SIMULATE=0`, `MOCK_APIS=0`, `ESCALATE_NURSE2_S=45`,
      `ESCALATE_GUARDIAN_S=90` (so the chain fits in the time slot).
- [ ] Run the server from **Terminal** (it has camera + mic permission; Termius does not).
- [ ] `.venv/bin/python -m silentsignal.capture.camera --list` with the Patient in the chair:
      `CAMERA_INDEX` in `.env` must be the index showing `face=True`. Or turn off the iPhone's
      Continuity Camera (iPhone Settings → General → AirPlay & Continuity) so it can't take over.
- [ ] `make run`, dashboard full-screen at http://localhost:8000.
- [ ] Patient sits calm for 2 min → the bed header says **personal baseline** (or press
      **Calibrate**).
- [ ] One test call earlier in the day reached the Nurse phone and "acknowledged" worked.

## The 3 minutes

| Time | On stage | Say |
|---|---|---|
| 0:00 | Dashboard: ward view, bed 04 green | "A stroke patient can't press a call button or say 'it hurts'. SilentSignal watches for what they *can* show." |
| 0:20 | Point at the 4 bars and the face mesh | "Face, sound, movement from the laptop; pulse from this bedside unit. Only numbers: no video or audio is stored. The mesh is landmarks only." |
| 0:40 | Patient starts a **slow, building grimace** | "It learnt this patient's calm in a 2-minute calibration, so it looks for change, not a generic face." |
| 0:55 | Amber **EARLY WARNING** strip, orange segment on the chart | "Before any alarm: discomfort rising, likely to cross the threshold in a few minutes. An early warning, not a certainty." |
| 1:10 | Patient: **grimace + groan + restless, hand on belly** | (let it happen, 5–15 s) |
| 1:25 | Bed turns red: **ALERT SENT · GRIMACE + MOANING + RESTLESSNESS**; laptop speaks; OLED inverts and buzzes; **Nurse's phone rings** | "Every alert has a reason. Gemini writes the one-liner, it never decides. ElevenLabs is calling the nurse right now." |
| 1:45 | Nurse answers on speaker; agent reads the alert; Nurse says **"acknowledged"** | "No app, no login: she just says acknowledged." |
| 2:00 | Dashboard **ACKNOWLEDGED → RECOVERY**, buzzer stops, timeline shows call + ack time | "The chain stops. If nobody answers, it goes to a second nurse at 2 minutes and the family at 4, in Tamil." |
| 2:15 | Patient relaxes; recovery line "pain eased after N min" | "And it closes the loop: did the care work?" |
| 2:30 | Click **Generate shift summary** | "At handover, Gemini writes the shift summary from the event log." |
| 2:45 | Close on ward view + limitations line | "Acted data, not clinically validated, and it can't see pain that leaves no sign. It supports nurses; it doesn't replace them." |

## When something fails

| Failure | Do this (keep talking) |
|---|---|
| **No Wi-Fi** | Phone hotspot; laptop and Pi join it (Pi needs the hotspot pre-saved). Phone call still needs internet: if none, switch to `MOCK_APIS=1` (below). |
| **Patient view says "NO FACE IN VIEW" while someone is there** | Wrong camera (usually the iPhone grabbed index 0): Ctrl-C, run `camera --list`, fix `CAMERA_INDEX`, `make run`. |
| **Camera / mic fails** (permission, driver) | Ctrl-C, `make sim` (SIMULATE=1). The scripted patient runs the same story: calm 40 s → early warning → alert ~110 s. Ack from the dashboard. Shorten with `DEMO_CALM_S=20 DEMO_RISE_S=40 make sim`. |
| **Phone call doesn't ring** (API down, Twilio) | Say "the call is placed by ElevenLabs; here's the request on the timeline", then acknowledge on the dashboard or the Telegram button. |
| **Gemini slow / down** | Nothing to do: every message falls back to a template after 4 s; the timeline shows `TEMPLATE`. |
| **All APIs down** | `MOCK_APIS=1 make run` (or `make sim`): every call/message is logged on the timeline as "(mock)"; spoken alerts use cached audio in `data/audio/` or the macOS voice. |
| **Pi offline** | Dashboard shows "pulse sensor offline" and fusion drops pulse: point at it ("it degrades, it doesn't lie"). |
| **False alarm on stage** | Acknowledge it: "and this is why every alert carries its reason". |

## Rehearse

`make sim` twice end to end; then the live version twice with the real call. Time it.
