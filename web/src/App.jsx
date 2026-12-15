import { useEffect, useState } from "react";
import { useWard } from "./useWard.js";
import WardGrid from "./components/WardGrid.jsx";
import BedView from "./components/BedView.jsx";
import CentralAlarm from "./components/CentralAlarm.jsx";
import Icon from "./components/Icons.jsx";

function Clock() {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return <span className="clock">{now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>;
}

export default function App() {
  const ward = useWard();
  const { conn, mode, beds, live } = ward;
  const alerting = beds.filter((b) => ["ALERT", "ESCALATED"].includes(b.state)).length;

  return (
    <div className={`app ${live && conn !== "live" ? "app-stale" : ""}`}>
      <header className="topbar">
        <div className="brand">
          <Icon name="pulse" />
          <span className="brand-name">SilentSignal</span>
          <span className="brand-ward">Ward 3B</span>
          <span className="brand-claim">Supports staff, not clinically validated</span>
        </div>
        <div className="topbar-right">
          {alerting > 0 && <span className="badge badge-alert">{alerting} alert{alerting > 1 ? "s" : ""}</span>}
          {mode.simulate && <span className="badge badge-sim">SIMULATION</span>}
          {mode.mock_apis && <span className="badge">MOCK APIS</span>}
          <span className={`conn conn-${conn}`}><i />{{ live: "Connected", connecting: "Connecting", offline: "Offline" }[conn]}</span>
          <Clock />
        </div>
      </header>

      {live && conn !== "live" && (
        <p className="stale" role="alert">Connection to the server lost. The values below are the last ones received.</p>
      )}

      <CentralAlarm live={live} connected={conn === "live"} />

      <WardGrid beds={beds} liveBed={mode.live_bed} simulate={mode.simulate} />

      {live ? (
        <BedView ward={ward} />
      ) : (
        <div className="panel empty">
          {conn === "live" ? "Waiting for the first reading…" : "Connecting to the SilentSignal server…"}
        </div>
      )}

      <footer className="foot">
        {mode.simulate ? "Synthetic ward replay, no clinical validation." : "Prototype monitoring, staff assessment required."}
      </footer>
    </div>
  );
}
