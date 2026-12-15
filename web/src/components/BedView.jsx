import { useState } from "react";
import { post } from "../useWard.js";
import SignalBars from "./SignalBars.jsx";
import ScoreChart from "./ScoreChart.jsx";
import FaceMesh from "./FaceMesh.jsx";
import ScalePanel from "./ScalePanel.jsx";
import PiPanel from "./PiPanel.jsx";
import Timeline from "./Timeline.jsx";
import { CareCard, CareSheet } from "./Care.jsx";

const LEVEL = { calm: "CALM", watch: "WATCH", discomfort: "DISCOMFORT", strong_pain: "STRONG PAIN", no_signal: "SIGNAL NOT PRESENT" };
const CHAIN = [["nurse_1", "NURSE 1", "0 min"], ["nurse_2", "NURSE 2", "2 min"], ["guardian", "GUARDIAN", "4 min"]];

function Banner({ live, replayUrl, onReplay }) {
  const st = live.state?.state;
  const head = live.headline;
  if (st === "ALERT" || st === "ESCALATED") {
    const alertHead = head || (live.state?.alert_reasons || []).slice(0, 3).join(" + ").toUpperCase();
    return (
      <div className="banner banner-red">
        <span className="banner-main">{st === "ESCALATED" ? "ESCALATED" : "ALERT SENT"} · {alertHead || "DISCOMFORT"}</span>
        <span className="banner-sub mono">
          {replayUrl && <button className="btn btn-small btn-banner" onClick={() => onReplay(replayUrl)}>▶ REPLAY</button>}
          confidence {live.confidence} · {LEVEL[live.level]}
        </span>
      </div>
    );
  }
  if (st === "ACKNOWLEDGED" || st === "RECOVERY") {
    return (
      <div className="banner banner-blue">
        <span className="banner-main">{st === "ACKNOWLEDGED" ? "ACKNOWLEDGED" : "RECOVERY · DID THE CARE WORK?"}</span>
        <span className="banner-sub mono">{LEVEL[live.level]} · score {live.score.toFixed(2)}</span>
      </div>
    );
  }
  if (live.level === "no_signal") {
    return (
      <div className="banner banner-grey">
        <span className="banner-main">SIGNAL NOT PRESENT</span>
        <span className="banner-sub mono">patient not visible or audible — this is not "calm"</span>
      </div>
    );
  }
  const amber = st === "WATCH" || live.trend?.rising || ["watch", "discomfort", "strong_pain"].includes(live.level);
  return (
    <div className={`banner ${amber ? "banner-amber" : "banner-green"}`}>
      <span className="banner-main">{st === "WATCH" && live.level === "calm" ? "WATCH" : LEVEL[live.level]}{head ? ` · ${head}` : ""}</span>
      <span className="banner-sub mono">monitoring · confidence {live.confidence}</span>
    </div>
  );
}

function Escalation({ state }) {
  const contacted = new Set(state?.contacted || []);
  const active = ["ALERT", "ESCALATED"].includes(state?.state);
  const acked = ["ACKNOWLEDGED", "RECOVERY"].includes(state?.state) || (!active && state?.ack_t);
  return (
    <div className="chain">
      {CHAIN.map(([k, name, at]) => (
        <div key={k} className={`chain-step ${contacted.has(k) ? (acked ? "done" : "on") : ""}`}>
          <span className="label">{name}</span>
          <span className="mono chain-at">{contacted.has(k) ? (acked ? "called · stopped" : "calling") : `at ${at}`}</span>
        </div>
      ))}
    </div>
  );
}

export default function BedView({ ward }) {
  const { live, history, events, lastTick, waveRef } = ward;
  const [busy, setBusy] = useState("");
  const [summary, setSummary] = useState(null);
  const [careOpen, setCareOpen] = useState(false);
  const [replay, setReplay] = useState(null);
  const alertT = live.state?.alert_t;
  const replayUrl = alertT
    ? [...events].reverse().find((e) => e.bed === live.bed && e.action === "evidence_replay" && e.t >= alertT - 5)?.url
    : null;
  const [allBeds, setAllBeds] = useState(false);
  const bed = live.bed;
  const st = live.state?.state;
  const canAck = st === "ALERT" || st === "ESCALATED";
  const bl = live.baseline || {};

  const act = async (name, fn) => {
    setBusy(name);
    try { await fn(); } finally { setBusy(""); }
  };

  return (
    <main className="bed">
      <div className="section-head">
        <span className="label">BED {bed} · LIVE</span>
        <span className="label muted">
          model {live.model} · threshold {live.threshold.toFixed(2)} ·{" "}
          {bl.calibrating ? `calibrating ${Math.round(bl.progress * 100)}%` : bl.calibrated ? "personal baseline" : "default baseline"}
          {live.vision_fps ? ` · vision ${live.vision_fps} fps` : ""}
        </span>
      </div>

      <Banner live={live} replayUrl={replayUrl} onReplay={setReplay} />

      {live.trend?.rising && !canAck && (
        <div className="early mono">
          ▲ EARLY WARNING · discomfort rising, may cross the alert threshold in ~{Math.max(1, Math.round(live.trend.eta_min))} min
          <span className="muted"> (an early warning, not a certainty)</span>
        </div>
      )}

      <div className="bed-grid">
        <section className="panel">
          <div className="panel-head label">SIGNALS</div>
          <SignalBars live={live} />
          <div className="reasons">
            <span className="label">REASONS</span>
            {(live.reasons || []).length === 0 ? (
              <span className="muted mono">none</span>
            ) : (
              live.reasons.map((r) => <span key={r} className="reason mono">{r}</span>)
            )}
          </div>
          <CareCard bed={bed} care={live.care} />
        </section>

        <section className="panel">
          <div className="panel-head label">DISCOMFORT · LAST 5 MIN</div>
          <ScoreChart history={history} threshold={live.threshold} now={lastTick} />
          <div className="actions">
            <button className="btn btn-primary" disabled={!canAck || busy === "ack"}
                    onClick={() => act("ack", async () => {
                      await post(`/api/beds/${bed}/ack`, { by: "nurse (dashboard)" }); // stop the chain first
                      setCareOpen(true);                                                 // then ask what was done
                    })}>
              ACKNOWLEDGE
            </button>
            {live.care?.last && !live.care.last.noted && !canAck && (
              <button className="btn btn-note" onClick={() => setCareOpen(true)}>ADD CARE NOTE</button>
            )}
            <button className="btn" disabled={bl.calibrating || busy === "cal"}
                    onClick={() => act("cal", () => post(`/api/beds/${bed}/calibrate`))}>
              {bl.calibrating ? `CALIBRATING ${Math.round(bl.progress * 100)}%` : "CALIBRATE"}
            </button>
            <button className="btn" disabled={busy === "sum"}
                    onClick={() => act("sum", async () => setSummary(await post("/api/summary")))}>
              {busy === "sum" ? "WRITING…" : "GENERATE SHIFT SUMMARY"}
            </button>
          </div>
          <Escalation state={live.state} />
        </section>

        <div className="side-col">
          <section className="panel">
            <div className="panel-head label">PATIENT VIEW</div>
            <FaceMesh points={live.preview} simulate={live.simulate} devices={live.devices} />
          </section>
          <ScalePanel bed={bed} scale={live.scale} />
        </div>
      </div>

      <PiPanel live={live} waveRef={waveRef} />

      {careOpen && <CareSheet bed={bed} care={live.care} onClose={() => setCareOpen(false)} />}
      {replay && (
        <div className="sheet-backdrop" onClick={() => setReplay(null)}>
          <div className="sheet replay" onClick={(e) => e.stopPropagation()}>
            <div className="panel-head">
              <span className="label">EVIDENCE REPLAY · 25 S BEFORE THE ALERT</span>
              <button className="btn btn-small" onClick={() => setReplay(null)}>CLOSE</button>
            </div>
            <img src={replay} alt="Landmark-only replay of the moments before the alert" />
            <p className="sheet-note mono">Built only from face-mesh dots, body landmarks and signal levels. No video or
              audio was recorded. Kept 24 h.</p>
          </div>
        </div>
      )}

      {summary && (
        <section className="panel summary">
          <div className="panel-head">
            <span className="label">SHIFT SUMMARY · {summary.source === "gemini" ? "WRITTEN BY GEMINI" : "TEMPLATE"}</span>
            <button className="btn btn-small" onClick={() => setSummary(null)}>CLOSE</button>
          </div>
          <pre className="summary-text">{summary.text}</pre>
        </section>
      )}

      <section className="panel">
        <div className="panel-head">
          <span className="label">EVENT TIMELINE</span>
          <label className="toggle label">
            <input type="checkbox" checked={allBeds} onChange={(e) => setAllBeds(e.target.checked)} /> ALL BEDS
          </label>
        </div>
        <Timeline events={events} bed={bed} allBeds={allBeds} onReplay={setReplay} />
      </section>
    </main>
  );
}
