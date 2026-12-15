# The nurse's phone call, on an iPhone

With no ElevenLabs/Twilio keys, the calls to Nurse 1, Nurse 2 and the Guardian are only log entries. The page
`/call` lets a phone ring and behave like that call. No phone network is used, and the page says so.

## Run it

`make demo-bed04` listens on this Mac only (127.0.0.1), so an iPhone can't open it. Run this from the repository
root instead. It is the same demo, reachable from the local network:

```bash
PY=.venv/bin/python
(cd web && npm run build)
$PY -m prepare_bed04_demo
test -f data/models/synthetic-demo.joblib || $PY -m train_synthetic_demo
SIMULATE=1 MOCK_APIS=1 LIVE_BED=04 SERVER_HOST=0.0.0.0 SERVER_PORT=8042 ALERT_SUSTAIN_S=15 STRONG_PAIN_SUSTAIN_S=5 \
  SIM_SESSION=data/demo/bed04.jsonl SIM_SESSION_LOOP=0 SYNTHETIC_MODEL_PATH=data/models/synthetic-demo.joblib \
  SILENTSIGNAL_DB_PATH=data/demo/replay-$(date +%s).db $PY -m silentsignal.server.app
```

Bed 04 alerts about 36 s after the server starts, once per run. Restart the server to show it again: the phone
reconnects by itself and stays on duty.

## Set up the iPhone

1. Turn Silent Mode off and the volume up. Set Settings > Display & Brightness > Auto-Lock to Never.
2. In Safari, open `http://<mac>:8042/call`. `<mac>` is the Mac's name ending in `.local`, or its IP address.
3. Optional: Share > Add to Home Screen, then open it from the icon. It starts without Safari's bars.
4. Choose whose phone this is, then tap **Go on duty**. You should hear a chime. **Test ring** plays the ringtone.

The phone can only ring while the page is open on the screen. iPhones allow background calls only for installed
apps or HTTPS push, and this page is plain HTTP on the local network.

## What happens

| Moment | Phone | Alert |
| --- | --- | --- |
| The alert calls this person | Rings for 30 s | Active |
| Answer | Says and shows what is wrong. The Bed 04 demo plays the recorded clip in English, Hindi or Tamil | Active |
| Acknowledge | Confirms by voice and ends the call | Acknowledged by that person, channel `phone` |
| Decline, no answer, or end call | Shows that the bed is still alerting, with **Open the alert** | Active. Nurse 2 at 2 min and Guardian at 4 min as usual |
| Acknowledged somewhere else | Stops at once and says who | Acknowledged |
| Connection lost | Red bar and a warning beep. Reconnects by itself | Unchanged |
| Reconnected, alert still active | Rings again, unless this phone already answered or declined it | Active |
| Server restarted during an alert | "Check Bed 04 now". The server keeps active alerts in memory only, so a restart loses them | Lost |

## Server side

- `GET /call` serves `web/dist/call.html`, behind the same local-network and tunnel checks as the dashboard.
- `POST /api/beds/{bed}/ack` also takes `"channel": "phone"`, which requires `incident_id`.
- `POST /api/beds/{bed}/phone` with `incident_id`, `person` (`nurse_1`, `nurse_2`, `guardian`) and `status`
  (`ringing`, `answered`, `declined`, `missed`) adds one timeline entry. It never changes the alert.

As with the dashboard, there is no sign-in: anyone on the local network can open the page and acknowledge.
