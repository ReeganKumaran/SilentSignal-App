# SilentSignal

[![Tests](https://github.com/ReeganKumaran/SilentSignal-App/actions/workflows/tests.yml/badge.svg)](https://github.com/ReeganKumaran/SilentSignal-App/actions/workflows/tests.yml)

SilentSignal is a bedside monitoring prototype for patients who may be unable to report discomfort. It combines signals from facial expressions, sound, movement and pulse, then asks a nurse to check the patient and explains what triggered the alert. The nurse can acknowledge the alert, document the bedside check and see whether the signals settled and analyzed

Built for Unscripted HealthTech Buildathon 2026, Track 03 · *Health for Those Who Can't Speak Up*.

[Run the demo](#run-it) · [Architecture](#how-it-works) · [Validation](#what-has-been-checked-and-what-has-not) · [Repository map](#find-your-way-around)

![Dashboard during an alert in the scripted demo: check requested for bed 04, with the reasons and one button](docs/screens/dashboard-alert.png)

> SilentSignal supports nurses and does not replace them. It is a prototype, **not clinically validated**.

## Run it

The scripted Bed 04 demo runs on macOS or Linux with Git, Make, [uv](https://docs.astral.sh/uv/) and Node.js 20.19+ or 22.12+ on a [Vite-supported release line](https://vite.dev/guide/). Setup downloads the feature models and web dependencies. The demo needs no camera, Raspberry Pi, API key or account.

```bash
git clone https://github.com/ReeganKumaran/SilentSignal-App
cd SilentSignal-App
make setup
make demo-bed04
```

1. Open the [ward dashboard](http://localhost:8000).
2. Open the [nurse call page](http://localhost:8000/call) in a second window, select **Nurse 1** and press **Go on duty**. Do this before the alert, about 36 seconds after the server starts.
3. Answer and acknowledge the call, then record the bedside check on the dashboard. Restart the demo to replay the sequence.

Run `make test` from the repository root to run the automated tests. On Windows PowerShell, once your Python virtual environment and dependencies are ready, you can launch the Bed 04 demo with `.\run-bed04-demo.ps1`. For a separate phone on the local network, use the [phone setup guide](docs/PHONE_CALL.md). For live sensors and real calls, see the [setup guide](docs/SETUP.md).

## How it works

[Open the full architecture in draw.io][architecture-drawio] · [Original draw.io file with system, decision and response views](docs/diagrams/SilentSignal.drawio)

```mermaid
---
title: SilentSignal system architecture
---
flowchart TB
  subgraph inputs["Bedside and demo inputs"]
    media["Camera + microphone"]
    pi["Raspberry Pi + ADS1115<br/>Pulse sensor, OLED, buzzer"]
    sim["Simulator<br/>Scripted or recorded feature frames"]
  end

  subgraph host["Ward host · Python"]
    capture["Capture + feature extraction<br/>MediaPipe face and pose, YAMNet, optional rPPG"]
    fusion["Per-bed fusion · 1 Hz<br/>Personal baseline, score, confidence, reasons"]
    incident["Alert state machine<br/>Sustain, escalate, acknowledge, recover"]
    dispatch["Dispatcher<br/>Template fallback, speech, calls, messages"]
    api["FastAPI<br/>REST, WebSocket, pulse and webhook routes"]
    store[("SQLite + replay files<br/>Baselines, events, care, settings, evidence")]
    train["Offline training<br/>Labeled feature sessions, evaluation, model"]
  end

  subgraph ward["Care team · local network"]
    react["React dashboard + /call<br/>Live ward, central alarm, bedside check"]
    people["Nurses and guardian"]
  end

  subgraph providers["Optional external services"]
    gemini["Gemini<br/>Alert wording"]
    phone["Twilio / ElevenLabs<br/>Calls and speech"]
    telegram["Telegram<br/>Messages and landmark replay"]
  end

  media -->|Raw media in RAM| capture
  capture -->|Derived features| fusion
  sim -->|Feature frames| fusion
  pi <-->|Pulse data / bed status| api
  api -->|Pulse quality and rate| fusion
  fusion -->|Score and reasons| incident
  incident -->|Notification events| dispatch
  incident <-->|State updates / acknowledgements| api
  api <-->|Live state / care actions| react
  react <-->|Review / respond| people
  fusion <-->|Baseline and tuning| store
  incident -->|Events and care outcomes| store
  dispatch -->|Replay from landmarks| store
  api -->|History and evidence| store
  capture -.->|Labeled feature sessions| train
  train -.->|Optional trained model| fusion
  dispatch <-.->|Metadata / wording| gemini
  dispatch -.->|Call or speech request| phone
  dispatch -.->|Alert or replay| telegram
  phone -.->|Voice and ack webhooks| api
  telegram -.->|Ack via polling or webhook| api
  phone -.->|Call| people
  telegram -.->|Notification| people

  classDef service fill:#EEF4FF,stroke:#7096CA,color:#152742
  classDef data fill:#F3EEFF,stroke:#9D85CF,color:#35235F
  classDef external fill:#F2F4F7,stroke:#8692A4,color:#252F3E
  classDef client fill:#E7F6EC,stroke:#6FA986,color:#16392A
  class capture,fusion,incident,dispatch,api service
  class store,sim,train data
  class gemini,phone,telegram external
  class media,pi,react,people client
```

Dashed arrows show optional provider and offline training flows. The browser call workflow and central dashboard alarm work in the scripted demo with external APIs mocked.

1. **Collect signals.** MediaPipe extracts face and pose features, and YAMNet classifies microphone audio. A Raspberry Pi can post pulse readings and receive bed status over the local network. The demo feeds feature frames into the same ward loop.
2. **Evaluate each bed.** Once per second, the fusion engine compares features with the patient's calm baseline and produces a score, confidence and reason tags. Signal quality affects whether the bed can be assessed. A strong grimace can meet the threshold on its own, and the alert state machine applies sustain timers. Pulse supports other signals. PAINAD, FLACC and CPOT estimates are display-only. [Decision rules](docs/DESIGN.md)
3. **Notify the care team.** The state machine opens an alert and starts the response timers. FastAPI publishes live state to the dashboard and browser call page over WebSocket, and receives acknowledgements and care actions over REST. The dispatcher can also send a phone call or Telegram message when configured. Gemini supplies wording after the alert decision, with a local template as fallback.
4. **Acknowledge and follow up.** Under the 10-second escalation rule, the alert call rings for 10 seconds for Nurse A; if Nurse A does not pick up, the call forwards to Nurse B. If Nurse B declines/cuts the call, it triggers the centralized alarm and forwards the alert to the duty doctor (with the guardian notified when configured). The dashboard, browser call page, phone callbacks and Telegram can acknowledge the incident. Care notes and recovery outcomes are stored locally, and a false-alarm verdict can adjust that bed's threshold. [Call flow](docs/PHONE_CALL.md)
5. **Keep records locally.** SQLite holds feature frames, events, baselines, care notes and bed settings. Short replay GIFs are generated from derived landmarks and signal levels. Labeled feature sessions support optional offline training. [Technical specification](docs/TECHNICAL_SPEC.md)

<details>
<summary>Detailed decision and response diagrams</summary>

![Decision flow from signal quality and personal baseline to score, threshold and alert timing](docs/diagrams/decision.svg)

![Response flow from the first nurse call through acknowledgement, escalation, central alarm and follow-up](docs/diagrams/response.svg)

</details>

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

- Raw camera frames and microphone audio stay in memory on the ward host. Stored artifacts include feature numbers, alert events, care notes and derived replays. [Privacy details](docs/PRIVACY.md)
- Gemini receives whitelisted alert metadata. Twilio and ElevenLabs receive the text and call details they need. If configured, Telegram can also receive landmark replays and generated voice notes.
- The dashboard and `/call` are local by default. The live-call tunnel exposes webhook routes. The optional `PUBLIC_DEMO=1` setting permits limited public demo access only when beds are simulated and external APIs are mocked.
- The interface labels simulated data.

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

## Team

|   |   |   |
|:---:|:---:|:---:|
| <a href="https://github.com/ReeganKumaran"><img src="https://github.com/ReeganKumaran.png?size=160" width="80" alt="Reegan Kumaran"></a><br>**Reegan Kumaran**<br>[@ReeganKumaran](https://github.com/ReeganKumaran) | <a href="https://github.com/harsshadmax"><img src="https://github.com/harsshadmax.png?size=160" width="80" alt="Harsshad PA"></a><br>**Harsshad PA**<br>[@harsshadmax](https://github.com/harsshadmax) | <a href="https://github.com/vishalsundara-hue"><img src="https://github.com/vishalsundara-hue.png?size=160" width="80" alt="Vishal"></a><br>**Vishal**<br>[@vishalsundara-hue](https://github.com/vishalsundara-hue) |

Built with MediaPipe, YAMNet, FastAPI, React, Raspberry Pi, Gemini, ElevenLabs and Twilio by the SilentSignal team.

[architecture-drawio]: https://app.diagrams.net/?grid=0&pv=0#create=%7B%22compressed%22%3Atrue%2C%22type%22%3A%22xml%22%2C%22data%22%3A%227V3bcqO4Fv0aHjMFwmD70Td6TlW6Oyfpmjn9KINsqyIQIwk76a8%2FJSFhruNOmvjabyAQOFp77buI5c7il08MppvPNELEAjaMYCrwFs0ooYxb7twCAGaCWgBY7sKyJ5Y7Y5SK4iR%2BmSEiZ%2BIov9uWt4Kg%2BwZH3WCnkKFE%2FOQcgQVB%2BbwtJBnKR58wQYl4wusEypv5Kxcoln8ECzdYoFBkTE%2Fi4pXoSQK9CMudbkRMLHfuWO4UErxOLHdO0Epe2SImcAjJRA%2FHOIrk5OmKypf9kM8BtjnXD3b0uVo39SLXmToBGFjuVP9uxAR66VwCNeQu1B%2F%2FCdEYCfZqAfulvED2a%2BVshyOxyUd8W49tEF5v9CPdUT4GNY7r4rFyVK%2B3O7NAoNe7c%2FlxkmaCN9Z%2FiiKOIyRfkUQWsCMUUzmrdHdp4fkOxwQmciW5gMwspSuXcifxekphKEd2DKZVhFaYkNLKBsNgFEzUcxh9RqUrc28%2BWfwbFiUMHb8Fw96xGowaYHl%2BC1jOyOkLrQ3looHV35BJiPJrtjUD1nRoAfvhVWxocrNYOaACFhh6TbRcv4nWEPSG1k4BU0NrBqXmsgWCcRktQkOl6RIkdpQ93yxso7FXJZk3buAGzFhFJXqDvnBLGd3iCLGmWvyaCkxzk4ReBGLaOiG2xSG6Xb04HAxOrRljFGHYQrYYMageNbWAHeOQ0XRDk6bvwGiWRCjSa%2FI2cBbDwF%2FM2sDxg8l45LeA47tjMGkB56fA2Fvhn9V%2BA9AAxGkFBAx7IxFuoPEIebpETP3OB1ygMpk%2FOY7jWcAn0klbMgv4a3n0kBEudSVHCafMAjML2F%2FvF%2FP8aJn9%2BIHYtQMJjPt3OiQ5jlv88zgjUEhU6qg9hQynAkmXRF62GQopk4gAe4Vg7rjbKwbjFoX5K%2BAF7mIRBG3gjecjbxY0wXM94HrBB4LnjkanBi%2BE6T5WqmhGPa5JuIcGvQgGQ2nnmth%2Bllr2AacKQomLiQ9SKpkqafl98vkLEvkx3ZtL9vDwqV%2BuLoJBO9xDe%2BzPJi1c9cBwAN4Lt3G9z1jlrjKuUKtB%2FYDY3TLnn75h73Y6FrD%2F%2FNGiehHjGrkl5IhgaTIlpDykTB%2BGNFnhCCWhPmcIcprwm0IZSLt1ZJhxEsplbwaCE4KYDAG5gEJSM4bhRgHXUNEZFxAnOWyIh5CoCfIMhs8J3REUrQtUQ7rt286eG6quPzg5rBHmKRThpgHrXF%2BQINSR%2FIbiNAfPXkFCljB81jxNEZLPUkSFhPD8MEacw3XPlvfcSeoNj6%2BLYYv%2FG0AuJg%2F%2FaaL4uHj6luPzN1o%2B0fDZGNBUe8C5kd2h5YbSZ0lKmolrB7HOycKZOqbrK5S1qzu%2F%2F73HYu86MZQSKH%2F4ChMJSh3dqTagmoJoixLpN%2BbMNMaUIyFwsi7uMYa1nlHYwFQehq8EJxFirnxTjvr90iArtcBaycLXTCjTnY9zjZF99r71YeEYVYXD852mcIA24TC5iV8XDsGUDa2niFar3Fuy1XWcrJsScQ%2BXiNQiIo64dM4KAYAkg7kTrvR2XsS54HDpzXw%2FgQPNEAybbtVjPmpHkG%2BWNE%2B258y3QCBtawvAeCsxzRPAiugoEUy505BAFusMRlFkCTdIGu4LTmWYXHcnvIPxyTNSiKYtpcYvGeNSN2sju84gizBMbgqNU%2Fi7axTjpOkkfdLDdUqZ4GZHWaSUap%2B6EASDYNgGz8gfg4nJopfGgQcC%2BYe%2BD55KgeGMEwqlVHkJoW87TDDVjwL2gkiP5h4uW1yfWR55aGqZmOTqkTuDpK1ABK2ZrDHW0SsuNJN7JjbUeBGYRDGUxcjCx7166M4gZatKWXddidtHuFNxvCp32dIBtR8nnxvIyASOqfJRJjZ0LdN5i%2F3otIpdCacmHpPxYNJio7yJD%2Fw6HhI3lEQTxuhOBioEco5DOfiCxf8sd27%2F4Q09ff5dv1IezyUCtjl5NSeJYK96mjn9Xr62n6bOzDwiXexpEQiZXx2hFcyU3Ouj%2B%2Fb7UrhG5ikPBIYozuVINUwZgVNJsi5x00OcZkzxoVqjFJCtkb6zhHRTLBkiUHZtVR7aW1ngriNlPEcMb8sBCr8sAbt%2B8dp3ApUlrKI0yjK2x%2FloIsZx3CVewaE64G%2FhOjfdVRSBe5cqNXXCmEqhmRtSilWSrHjygxwoxS9%2B1UyD8bgmoY0pjj04MMUCQf479iJe%2FEE%2F3%2FZw15b6Na0MERSw8Jzzopys1mSXQAHVwtStdo2i%2FV5RwYfUbkXp7nXwBTHDoF0mhhaBY7PCHToVEXc89w%2FvEC%2Fqk4bAb0zqgxkwxV32wLDjnwwSLF6LAISpytblOB7vYkDV8XAu0%2FEodN55mIdxLXXiOR8i0vkfeNdZkH%2FKmyWMNHf0R5yvQF%2BOSq%2Fv7FhSIWj8EZJeVmFlYS8LwdF8bPPSu87mgS9U4BUOdSmpKD5et051LsyraJe0qlopy1oZ7WOrVlD3vIejwz5GfZLveh%2BikAs%2BtPngT7otKksjqLontBteanmKL4QdB1zxG86AdJPm133yN3cA3bUXlHV12LTp5VKYt4LYeeftFcjgrYaDrZ5wIQfH1tbDgX0wuDs4yfMHH6Kt1arcdZTlH9EWo11BD4Z4SqUbfem8uAndvN%2F5WKZGSRuWybEXgKPpZh24tbf3mX69InATWd7GdemidxMq%2BW1RWyEBR3ejh%2B9xo2uTfPdDneh2eix0CKnJof0WmomQXlYp5110uPbQ8mSE8AbvIER90scQwoTbHYR4LPq%2FGY1LbTNXz4W6abDdK8v1VbNqfdPk7eFku%2Fz9ieX4vmrSuXngfMXvJpziN1ROji9epiGofVPDv29YOHsxk537xet%2Be8PdbUIF%2BkeTO%2FXGrrpw6XMr6j4lge1bYS5E6G5Y0ZU0y3kUiQe1r9Y4pmrc7W%2FW6srNGb26mx07JD4jASt9RF1bIi4mQfFhVHEuMIHc7XTu5eHYVKn3zo3Ho0NUGZmPq3VO6ZUr7VtV5P4T8x0as%2FvEZuifDBUa6pzp8hO8KKhww7wosD81LXzvIC0cGxya0ysvOvcBmf10%2BhtNrdt7LpIRvy1FdffXqUnh2M7gICvqmx1bJvXSnS01RWtzyF8Ulz5npT6jYr63cbER7k30TrV1ZO99gTNoyi4U%2FFuasuuTPqop2yiKVk5MFAu2aqNhSglRMUZuMIpP0VwoM27UYlS9gTMgR0Pxjw4bi4HnH5jSn6noaE7J44rblX37eqzCCbpPCqXb9UWSSs%2F2DUnZFfge3Ro27UPQ%2BlGyQ3fYhzdhgaDyD0PySfv%2FOeIu%2Fg8%3D%22%7D
