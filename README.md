# SilentSignal

[![Tests](https://github.com/ReeganKumaran/SilentSignal-App/actions/workflows/tests.yml/badge.svg)](https://github.com/ReeganKumaran/SilentSignal-App/actions/workflows/tests.yml)

**It notices pain in patients who cannot tell anyone, and makes sure a person goes to the bed.**

Unscripted HealthTech Buildathon 2026, Track 03: *Health for Those Who Can't Speak Up*

After a stroke, with dementia, or in intensive care, a patient may be in pain and unable to say so. Nurses check
between rounds; in between, nobody knows. SilentSignal watches face, sound, movement and pulse, asks a nurse to
check **with plain reasons**, phones them, and sounds an alarm if nobody takes the call.

![Dashboard during an alert in the scripted demo: check requested for bed 04, with the reasons and one button](docs/screens/dashboard-alert.png)

> SilentSignal supports nurses and does not replace them. It is a prototype, **not clinically validated**.

## Run it

Needs macOS or Linux, [uv](https://docs.astral.sh/uv/) and Node 20+. **No camera, Raspberry Pi, API key or account.**

```bash
git clone https://github.com/ReeganKumaran/SilentSignal-App && cd SilentSignal-App
make setup          # models, Python 3.11 environment, dashboard
make demo-bed04     # http://localhost:8000  alert after about 36 s
make test           # all automated tests
```

Open `http://localhost:8000/call` in a second window and press **Go on duty** to receive the nurse's call.
Live camera, Raspberry Pi and real phone calls: [docs/SETUP.md](docs/SETUP.md).

## How it works

![System diagram: bedside sensors, features on the laptop, fusion, alert state machine, people](docs/diagrams/system.svg)

1. **Sense.** Camera, microphone and a Raspberry Pi pulse sensor. Pictures and sound become numbers in memory and are
   never stored or sent.
2. **Decide.** Once a second, the numbers are compared with this patient's own calm baseline and combined into a score,
   a confidence and reasons such as `grimace: brow lowered + eyes squeezed`.
3. **Alert a person.** Dashboard, phone call, phone app and, if nobody responds, a central alarm.
4. **Follow up.** The nurse records what they found and did; SilentSignal tracks whether it helped.

### How one second becomes a decision

![Decision diagram: visibility check, personal baseline, weighted score or pain face alone, threshold, hold time, alert](docs/diagrams/decision.svg)

The language model (Gemini) only writes sentences; it **never decides whether to alert**. The decision is a small, readable rule
([`fusion/model.py`](silentsignal/fusion/model.py), [`fusion/engine.py`](silentsignal/fusion/engine.py)).

### What happens after an alert

![Response diagram: call to nurse 1, acknowledgement by pressing 1, escalation, central alarm, follow-up](docs/diagrams/response.svg)

All three diagrams are pages of one draw.io file: [docs/diagrams/SilentSignal.drawio](docs/diagrams/SilentSignal.drawio)
(open it at [app.diagrams.net](https://app.diagrams.net)).

## What is different about it

| Idea | Why it matters | Code | Tests |
|---|---|---|---|
| **Says "unable to assess", never a false "calm"** | A covered camera must not look like a comfortable patient | [`engine.py`](silentsignal/fusion/engine.py) | [`test_fusion.py`](tests/test_fusion.py), [`test_alerts.py`](tests/test_alerts.py) |
| **A pain face alone is enough** | Many of these patients cannot make a sound | [`engine.py`](silentsignal/fusion/engine.py) | [`test_fusion.py`](tests/test_fusion.py) |
| **Speaks the nurses' language** | Auto-estimated PAINAD, FLACC and CPOT, each item explained, unknown items marked | [`scales.py`](silentsignal/fusion/scales.py) | [`test_scales.py`](tests/test_scales.py) |
| **The loop closes** | Call, escalation, central alarm, acknowledgement, bedside check, "did it help?" | [`state_machine.py`](silentsignal/alerts/state_machine.py), [`ward.py`](silentsignal/server/ward.py) | [`test_central_alarm.py`](tests/test_central_alarm.py), [`test_call_app.py`](tests/test_call_app.py) |
| **Learns from the ward** | A false-alarm tap makes that bed stricter; care notes show what eased this patient before | [`care.py`](silentsignal/alerts/care.py) | [`test_care.py`](tests/test_care.py) |
| **Evidence without video** | Each alert has a 25 s replay drawn from face dots and signal bars, deleted after 24 h | [`evidence.py`](silentsignal/alerts/evidence.py) | [`test_evidence.py`](tests/test_evidence.py) |
| **No made-up heart rate** | A rate appears only for a steady, repeating pulse; pulse never alerts alone | [`pulse.py`](pi/pulse.py) | [`test_pi_stream.py`](tests/test_pi_stream.py) |

| If nobody takes the call | The nurse's call, on a phone |
|---|---|
| ![Central alarm on the dashboard: nurse 1 did not take the call](docs/screens/central-alarm.png) | ![Phone app: on duty, incoming call, in call with the reasons, acknowledged](docs/screens/phone-call.png) |

## What has been checked, and what has not

| | Status |
|---|---|
| Automated tests | Run on every push; see the badge above |
| Live camera and microphone | Works: 30 frames a second, shown in the browser about 10 ms after capture (MacBook Pro) |
| Raspberry Pi 5 + ADS1115 | Works: 249 samples a second, live on the dashboard, no read errors |
| Real phone call through Twilio | Works on a trial account: phone rang, alert message fetched, key press received |
| Pressing 1 on a real phone during a real alert | Covered by automated tests; not yet done end to end on a phone |
| Phone app | Tested in a phone-sized browser; not confirmed on a physical iPhone |
| Heart rate from a real finger | **Not confirmed**: our signal was too noisy, so the app shows no number |
| Pain detection accuracy | **Not measured on patients.** The 97% balanced accuracy in the scripted demo is on synthetic data made from the same templates, so it says nothing about real pain |

## Safety, privacy and security

- **On the device:** video and audio stay in memory. Only numbers, reasons and events are stored
  ([docs/PRIVACY.md](docs/PRIVACY.md)).
- **Outside services** get text and numbers only: Gemini words the alert, Twilio or ElevenLabs speaks it. With no
  internet or keys, the built-in wording is used and the dashboard, phone app and alarm keep working.
- **Network:** only devices on the local network can open the dashboard. A public tunnel reaches the phone-call
  webhooks and nothing else ([`app.py`](silentsignal/server/app.py), [`test_smoke.py`](tests/test_smoke.py)).
- **Simulated data is always labelled** on screen.

## Limitations

- Not a medical device. Thresholds come from a small team acting, not from patients.
- Patients who show no outward signs (deep sedation, or conditions such as CIPA) cannot be detected.
- A turned or covered face, poor light or blankets reduce what can be seen; the app then says so.
- The pulse sensor is hobby-grade and used for trends only.
- The Tamil and Hindi messages still need a check by native speakers.

**Next:** review with nurses, then a silent trial that records alerts without calling anyone, to measure false alarms per
bed and missed pain against nurse-scored PAINAD.

## Find your way around

| Path | What is there |
|---|---|
| [`silentsignal/`](silentsignal) | Server: `capture` → `features` → `fusion` → `alerts` → `integrations`, plus `server` (FastAPI, WebSocket), `storage` (SQLite), `sim` |
| [`web/`](web) | React dashboard (`src/`) and the phone app (`src/call/`) |
| [`pi/`](pi) | Raspberry Pi: pulse sensor, OLED, buzzer, [wiring](pi/WIRING.md) |
| [`training/`](training) | Record, build the dataset, train and evaluate |
| [`tests/`](tests) | Unit and end-to-end tests |
| [`docs/`](docs) | [Setup](docs/SETUP.md) · [Design rules](docs/DESIGN.md) · [Demo walkthrough and video](docs/BED04_DEMO.md) · [Phone app](docs/PHONE_CALL.md) · [Privacy](docs/PRIVACY.md) · [Metrics](docs/METRICS.md) · [Technical spec](docs/TECHNICAL_SPEC.md) |

Built with MediaPipe, YAMNet, FastAPI, React, Raspberry Pi, Gemini, ElevenLabs and Twilio by the SilentSignal team.

hello world
