import { useEffect, useState } from "react";
import { useWard } from "./useWard.js";
import { duration } from "./format.js";
import WardGrid from "./components/WardGrid.jsx";
import BedView from "./components/BedView.jsx";
import CentralAlarm from "./components/CentralAlarm.jsx";
import Icon from "./components/Icons.jsx";

const TITLE = document.title;
const CONN = { live: "Connected", open: "Waiting for data", connecting: "Connecting", offline: "Offline" };

function useNow() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return now;
}

function Clock() {
  const now = useNow();
  return (
    <time className="clock" dateTime={now.toISOString()}>
      {now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
    </time>
  );
}

/** Old values must never pass for current ones: says so, and how old they are. */
function Stale({ heardRef, onRetry }) {
  const now = useNow();
  return (
    <div className="stale">
      <p role="alert">Connection to the server lost. The values below are the last ones received.</p>
      <span className="stale-age">Last reading {duration((now - heardRef.current) / 1000)} ago</span>
      <button className="btn btn-small" onClick={onRetry}>Reconnect now</button>
    </div>
  );
}

function Waiting({ conn, onRetry }) {
  if (conn === "offline") {
    return (
      <main className="panel empty" role="alert">
        <h1>No connection to the SilentSignal server</h1>
        <p>This page keeps trying. Check that the server is running and that this computer is on the ward network.</p>
        <button className="btn btn-strong" onClick={onRetry}>Try again now</button>
      </main>
    );
  }
  return (
    <main className="panel empty" role="status">
      <span className="spinner" aria-hidden="true" />
      <p>{conn === "open" ? "Waiting for the first reading…" : "Connecting to the SilentSignal server…"}</p>
    </main>
  );
}

export default function App() {
  const ward = useWard();
  const { conn, mode, beds, live, heardRef, reconnect } = ward;
  const connected = conn === "live";
  const alerting = beds.filter((b) => ["ALERT", "ESCALATED"].includes(b.state)).map((b) => b.bed);
  const stale = !!live && !connected;

  // the browser tab tells it too, for a dashboard left behind other windows
  const title = stale ? `Offline · ${TITLE}` : alerting.length ? `(${alerting.length}) Check bed ${alerting.join(", ")} · ${TITLE}` : TITLE;
  useEffect(() => { document.title = title; }, [title]);

  return (
    <div className={`app ${stale ? "app-stale" : ""}`}>
      <header className="topbar">
        <div className="brand">
          <Icon name="pulse" />
          <span className="brand-name">SilentSignal</span>
          <span className="brand-ward">Ward 3B</span>
          <span className="brand-claim">Supports staff, not clinically validated</span>
        </div>
        <div className="topbar-right">
          {alerting.length > 0 && <span className="badge badge-alert">{alerting.length} alert{alerting.length > 1 ? "s" : ""}</span>}
          {mode.simulate && <span className="badge badge-sim">SIMULATION</span>}
          {mode.mock_apis && <span className="badge">MOCK APIS</span>}
          <span className={`conn conn-${conn}`}><i />{CONN[conn]}</span>
          <Clock />
        </div>
      </header>

      {stale && <Stale heardRef={heardRef} onRetry={reconnect} />}

      <CentralAlarm live={live} connected={connected} />

      {beds.length > 0 && <WardGrid beds={beds} liveBed={mode.live_bed} simulate={mode.simulate} />}

      {live ? <BedView ward={ward} /> : <Waiting conn={conn} onRetry={reconnect} />}

      <footer className="foot">
        {mode.simulate ? "Synthetic ward replay, no clinical validation." : "Prototype monitoring, staff assessment required."}
      </footer>
    </div>
  );
}
