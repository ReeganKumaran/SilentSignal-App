import { useEffect, useState } from "react";
import { useWard } from "./useWard.js";
import WardGrid from "./components/WardGrid.jsx";
import BedView from "./components/BedView.jsx";

function Clock() {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return <span className="mono">{now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>;
}

export default function App() {
  const ward = useWard();
  const { conn, mode, beds, live } = ward;
  const alerting = beds.filter((b) => ["ALERT", "ESCALATED"].includes(b.state)).length;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden>
            <rect width="32" height="32" rx="6" fill="#161614" />
            <path d="M5 17h6l3-8 4 15 3-7h6" stroke="#FF4D1F" strokeWidth="2.6" fill="none"
                  strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="brand-name">SilentSignal</span>
          <span className="label">WARD 3B · BEDSIDE MONITORING</span>
        </div>
        <div className="topbar-right">
          {mode.simulate && <span className="badge badge-sim">SIMULATION</span>}
          {mode.mock_apis && <span className="badge badge-mock">MOCK APIS</span>}
          {alerting > 0 && <span className="badge badge-alert">{alerting} ALERT{alerting > 1 ? "S" : ""}</span>}
          <span className={`conn conn-${conn}`}><i />{conn === "live" ? "LIVE" : conn.toUpperCase()}</span>
          <Clock />
        </div>
      </header>

      <WardGrid beds={beds} liveBed={mode.live_bed} />

      {live ? (
        <BedView ward={ward} />
      ) : (
        <div className="panel empty">
          <span className="label">{conn === "live" ? "WAITING FOR FIRST FRAME…" : "CONNECTING TO SILENTSIGNAL SERVER…"}</span>
        </div>
      )}

      <footer className="foot label">
        Supports nurses, does not replace them · no video or audio is stored · only feature numbers and reason tags
        leave this laptop · acted training data, not clinically validated
      </footer>
    </div>
  );
}
