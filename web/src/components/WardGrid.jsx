const STATE_TEXT = {
  NORMAL: "Monitoring",
  WATCH: "Watching",
  ALERT: "Nurse called",
  ESCALATED: "Escalated",
  ACKNOWLEDGED: "Acknowledged",
  RECOVERY: "Recovery",
};

const SCALE_TONE = { "no pain signs": "green", "pain unlikely": "green", mild: "amber", moderate: "orange",
                     severe: "red", "pain likely": "red" };

export function tone(b) {
  if (["ALERT", "ESCALATED"].includes(b.state)) return "red";
  if (b.level === "no_signal") return "grey";
  if (["ACKNOWLEDGED", "RECOVERY"].includes(b.state)) return "blue";
  if (b.state === "WATCH" || ["watch", "discomfort", "strong_pain"].includes(b.level) || b.rising) return "amber";
  return "green";
}

export default function WardGrid({ beds, liveBed }) {
  return (
    <section className="ward">
      <div className="section-head">
        <span className="label">WARD VIEW</span>
        <span className="label muted">bed {liveBed} live · others simulated</span>
      </div>
      <div className="ward-grid">
        {beds.map((b) => {
          const t = tone(b);
          return (
            <div key={b.bed} className={`tile tile-${t} ${b.live ? "tile-live" : ""}`}>
              <div className="tile-top">
                <span className="tile-bed">BED {b.bed}</span>
                {b.live ? <span className="chip chip-live">LIVE</span> : <span className="chip">SIM</span>}
              </div>
              <div className="tile-state">{b.level === "no_signal" ? "Signal not present" : STATE_TEXT[b.state] || b.state}</div>
              <div className="tile-meta mono">
                <span>{b.hr ? `HR ${Math.round(b.hr)}` : "HR —"}</span>
                <span>SCORE {(b.score ?? 0).toFixed(2)}</span>
              </div>
              {b.scale && b.scale.total !== null && (
                <div className={`tile-scale mono tone-${SCALE_TONE[b.scale.band] || "grey"}`}>
                  {b.scale.name} {b.scale.total}/{b.scale.max} · {b.scale.band}
                </div>
              )}
              {b.pulse_offline && <div className="tile-warn mono">PULSE SENSOR OFFLINE</div>}
              {b.rising && !["ALERT", "ESCALATED"].includes(b.state) && <div className="tile-warn mono">EARLY WARNING · RISING</div>}
              {["ALERT", "ESCALATED"].includes(b.state) && b.headline && <div className="tile-reason mono">{b.headline}</div>}
            </div>
          );
        })}
      </div>
    </section>
  );
}
