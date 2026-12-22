import { useEffect, useRef, useState } from "react";
import { post } from "../useWard.js";

const CYCLE_S = 1.6;
const CYCLES = 375; // 10 minutes are scheduled at a time

/** Two-tone alarm made with Web Audio, so it works without internet. Sounds until the returned function is called. */
function startSiren(ctx) {
  let osc, gain, stopped = false;
  const play = () => {
    osc = ctx.createOscillator();
    gain = ctx.createGain();
    osc.type = "square";
    const t0 = ctx.currentTime + 0.02;
    gain.gain.setValueAtTime(0, t0);
    for (let i = 0; i < CYCLES; i++) {        // hi-lo, hi-lo, pause
      const t = t0 + i * CYCLE_S;
      [[0, 960], [0.28, 720], [0.56, 960], [0.84, 720]].forEach(([d, hz]) => osc.frequency.setValueAtTime(hz, t + d));
      gain.gain.setTargetAtTime(0.35, t, 0.01);
      gain.gain.setTargetAtTime(0, t + 1.1, 0.02);
    }
    osc.connect(gain).connect(ctx.destination);
    osc.onended = () => { osc.disconnect(); gain.disconnect(); if (!stopped) play(); }; // nobody came yet: go on
    osc.start(t0);
    osc.stop(t0 + CYCLES * CYCLE_S);
  };
  play();
  return () => { stopped = true; gain.disconnect(); osc.stop(); };
}

/** Central station alarm: nobody took the call, so this screen sounds until someone acknowledges. */
export default function CentralAlarm({ live, connected }) {
  const alarm = live?.central_alarm;
  const incident = live?.state?.incident_id;
  const ctx = useRef(null);
  const [sound, setSound] = useState(false);     // browsers allow sound only after a click on the page
  const [muted, setMuted] = useState(null);      // the incident muted on this computer
  const [failed, setFailed] = useState(null);    // {incident, text}: an old error must not show on the next alarm
  const [busy, setBusy] = useState(null);        // the incident being acknowledged, until the server confirms it
  const on = !!alarm && muted !== incident;

  useEffect(() => {
    const unlock = () => {
      ctx.current ??= new (window.AudioContext || window.webkitAudioContext)();
      ctx.current.resume().then(() => setSound(ctx.current.state === "running"), () => {});
    };
    unlock();
    window.addEventListener("pointerdown", unlock);
    window.addEventListener("keydown", unlock);
    return () => { window.removeEventListener("pointerdown", unlock); window.removeEventListener("keydown", unlock); };
  }, []);

  useEffect(() => (on && sound ? startSiren(ctx.current) : undefined), [on, sound]);

  if (!alarm) {
    return sound ? null : <p className="alarm-hint">Alarm sound is off until you click anywhere on this page.</p>;
  }
  const acknowledge = async () => {
    setBusy(incident);
    setFailed(null);
    const r = await post(`/api/beds/${live.bed}/ack`, { incident_id: incident, by: "central station" });
    if (r.ok) return; // the next reading takes the alarm away
    setFailed({ incident, text: r.error });
    setBusy(null);
  };
  return (
    <section className="alarm" aria-label="Central alarm">
      <div className="alarm-text" role="alert">
        <strong>CENTRAL ALARM</strong>
        <span>Bed {live.bed}: {alarm.why}. Someone must go now.</span>
        {!sound && <span>Click anywhere to turn the alarm sound on.</span>}
        {failed?.incident === incident && <span className="alarm-error">{failed.text}</span>}
      </div>
      <div className="alarm-actions">
        <button className="alarm-go" disabled={!connected || busy === incident} onClick={acknowledge}>{busy === incident ? "Sending…" : "I am going"}</button>
        {on && sound && <button onClick={() => setMuted(incident)}>Mute this computer</button>}
      </div>
    </section>
  );
}
