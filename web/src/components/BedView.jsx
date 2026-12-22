import { useEffect, useState } from "react";
import { post } from "../useWard.js";
import StatusBand from "./StatusBand.jsx";
import SignalBars from "./SignalBars.jsx";
import ScoreChart from "./ScoreChart.jsx";
import FaceMesh from "./FaceMesh.jsx";
import ScalePanel from "./ScalePanel.jsx";
import PiPanel from "./PiPanel.jsx";
import Timeline from "./Timeline.jsx";
import Sheet from "./Sheet.jsx";
import Icon from "./Icons.jsx";
import { CareCard, CareSheet } from "./Care.jsx";
import DemoVoiceAlert from "./DemoVoiceAlert.jsx";
import SummarySheet from "./SummarySheet.jsx";

const CHECK_OUTCOMES = {
  concern_observed: "Concern observed",
  no_concern_observed: "No concern observed",
  unable_to_assess: "Unable to assess at bedside",
};

function ReplaySheet({ src, onClose }) {
  const [gone, setGone] = useState(false);
  return (
    <Sheet wide title="Evidence replay: 25 s before the alert" onClose={onClose}>
      {gone
        ? <p className="replay-gone" role="alert">This replay is no longer available. Clips are deleted after 24 hours.</p>
        : <img className="replay-img" src={src} width="480" height="300" onError={() => setGone(true)}
               alt="Landmark-only replay of the moments before the alert" />}
      <p className="note">Built only from face-mesh dots, body landmarks and signal levels. No video or audio was
        recorded. Kept 24 h.</p>
    </Sheet>
  );
}

export default function BedView({ ward }) {
  const { live, history, events, lastTick, waveRef, meshRef, soundRef } = ward;
  const [busy, setBusy] = useState("");
  const [acked, setAcked] = useState(null); // incident acknowledged here; the next reading confirms it
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [careOpen, setCareOpen] = useState(false);
  const [replay, setReplay] = useState(null);
  const alertT = live.state?.alert_t;
  const replayUrl = alertT
    ? [...events].reverse().find((e) => e.bed === live.bed && e.action === "evidence_replay" && e.t >= alertT - 5)?.url
    : null;
  const [allBeds, setAllBeds] = useState(false);
  const [outcome, setOutcome] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    if (!notice) return undefined;
    const id = setTimeout(() => setNotice(""), 6000);
    return () => clearTimeout(id);
  }, [notice]);
  const bed = live.bed;
  const st = live.state?.state;
  const canAck = st === "ALERT" || st === "ESCALATED";
  const incident = live.state?.incident_id;
  const check = live.state?.bedside_check;
  const bl = live.baseline || {};
  const checkDue = incident && live.state.ack_t != null;
  const careDue = live.care?.last && !live.care.last.noted && !canAck;

  // an error or a half-made choice belongs to one incident, never to the next
  useEffect(() => { setError(""); setOutcome(""); }, [incident]);

  const act = async (name, fn) => {
    setBusy(name);
    setError("");
    setNotice("");
    const result = await fn();
    if (!result.ok) setError(result.error);
    setBusy("");
  };

  return (
    <main className="bed">
      <StatusBand live={live} now={lastTick} simulate={live.simulate}>
        {checkDue && check && (
          <p className="check-done" role="status">
            <Icon name="ack" /><span>Bedside check recorded · {CHECK_OUTCOMES[check.outcome]}</span>
          </p>
        )}
        {checkDue && !check && (
          <div className="do-row">
            <select className="btn" aria-label="Bedside check outcome" value={outcome}
                    onChange={(event) => setOutcome(event.target.value)}>
              <option value="">Select bedside check outcome</option>
              {Object.entries(CHECK_OUTCOMES).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
            {careDue && <button className="btn" onClick={() => setCareOpen(true)}>Add care note</button>}
          </div>
        )}
        <div className="do-row">
          <button className="btn btn-primary" disabled={!canAck || busy === "ack" || acked === incident}
                  onClick={() => act("ack", async () => {
                    const r = await post(`/api/beds/${bed}/ack`, { incident_id: incident }); // stop the chain first
                    if (r.ok) setAcked(incident);
                    if (r.ok && !live.demo) setCareOpen(true); // then ask what was done (the scripted demo uses the bedside check)
                    return r;
                  })}>
            {busy === "ack" ? "SENDING…" : "ACKNOWLEDGE"}
          </button>
          {canAck && replayUrl && (
            <button className="btn btn-replay-lg" onClick={() => setReplay(replayUrl)}><Icon name="play" />REPLAY</button>
          )}
          {checkDue && !check && (
            <button className="btn btn-strong" disabled={!outcome || busy === "check"}
                    onClick={() => act("check", async () => {
                      const result = await post(`/api/beds/${bed}/bedside-check`, { incident_id: incident, outcome });
                      if (result.ok) setOutcome("");
                      return result;
                    })}>
              RECORD BEDSIDE CHECK
            </button>
          )}
          {careDue && !(checkDue && !check) && (
            <button className="btn" onClick={() => setCareOpen(true)}>Add care note</button>
          )}
        </div>
        {error && <p className="do-error" role="alert">{error}</p>}
        <p className="do-note" role="status">{notice}</p>
      </StatusBand>

      <div className="tools">
        {live.simulate && live.mock_apis && bed === "04" && (
          <DemoVoiceAlert incident={incident} alerting={canAck} />
        )}
        <div className="tools-bed">
          <span className="tools-note">
            {bl.calibrating ? "Keep the patient calm" : bl.calibrated ? "Personal baseline" : "Default baseline"} · model {live.model}
          </span>
          <button className="btn btn-small" disabled={bl.calibrating || busy === "cal"}
                  onClick={() => act("cal", () => post(`/api/beds/${bed}/calibrate`))}>
            {bl.calibrating ? `Calibrating ${Math.round(bl.progress * 100)}%` : "Calibrate"}
          </button>
          <button className="btn btn-small" onClick={() => setSummaryOpen(true)}>Shift summary</button>
        </div>
      </div>

      <div className="monitor">
        <section className="panel screen screen-face">
          <div className="panel-head"><h2>Patient view</h2><span className="head-note">dots only, no video</span></div>
          <FaceMesh meshRef={meshRef} points={live.preview} simulate={live.simulate} devices={live.devices}
                    demo={live.demo} raw={live.raw} />
        </section>
        <section className="panel signals">
          <div className="panel-head"><h2>Signals</h2></div>
          <SignalBars live={live} soundRef={soundRef} />
        </section>
        <PiPanel live={live} waveRef={waveRef} />
        <section className="panel score">
          <ScoreChart history={history} threshold={live.threshold} now={lastTick} />
        </section>
      </div>

      <div className="records">
        <ScalePanel bed={bed} scale={live.scale} />
        <CareCard bed={bed} care={live.care} />
        <section className="panel events">
          <div className="panel-head">
            <h2>Event timeline</h2>
            <label className="toggle">
              <input type="checkbox" checked={allBeds} onChange={(e) => setAllBeds(e.target.checked)} /> All beds
            </label>
          </div>
          <Timeline events={events} bed={bed} allBeds={allBeds} onReplay={setReplay} />
        </section>
      </div>

      {careOpen && (
        <CareSheet bed={bed} care={live.care} onClose={() => setCareOpen(false)}
                   onSaved={() => { setCareOpen(false); setNotice("Care note saved."); }} />
      )}
      {replay && <ReplaySheet src={replay} onClose={() => setReplay(null)} />}
      {summaryOpen && <SummarySheet onClose={() => setSummaryOpen(false)} />}
    </main>
  );
}
