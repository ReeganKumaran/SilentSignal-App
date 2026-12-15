# Bed 04 demonstration

Run the Windows launcher from the [README](../README.md). To use a Python virtual environment on macOS or Linux after building the dashboard:

```bash
.venv/bin/python -m prepare_bed04_demo
.venv/bin/python -m train_synthetic_demo
SIMULATE=1 MOCK_APIS=1 LIVE_BED=04 SERVER_HOST=127.0.0.1 SIM_SESSION=data/demo/bed04.jsonl \
  SIM_SESSION_LOOP=0 SYNTHETIC_MODEL_PATH=data/models/synthetic-demo.joblib .venv/bin/python -m silentsignal.server.app
```

1. Select Bed 04 and show the synthetic facial landmarks and signal panel.
2. Around second 36, read the reason for the check request and show the mock nurse call.
3. Click **Acknowledge**. Select a bedside outcome and click **Record bedside check** before the signal outage.
4. Around second 55, show **Unable to assess** and the gap in the chart. The existing incident and recorded bedside check remain visible.
5. Around second 125, the data returns. The system requires a fresh 60 seconds of continuous, usable low-signal observations before reporting a return to baseline.

A check is an observation entered by a caregiver. Acknowledgement only stops escalation. The desktop demo uses mock notifications and synthetic features. No patient outcomes or live phone delivery have been verified.
