import Icon from "./Icons.jsx";

const STATE_TEXT = {
  NORMAL: "Monitoring",
  WATCH: "Watching",
  ALERT: "Check requested",
  ESCALATED: "Escalated",
  ACKNOWLEDGED: "Acknowledged",
  RECOVERY: "Recovery",
};

export function tone(b) {
  if (["ALERT", "ESCALATED"].includes(b.state)) return "red";
  if (b.level === "no_signal") return "grey";
  if (["ACKNOWLEDGED", "RECOVERY"].includes(b.state)) return "blue";
  if (b.state === "WATCH" || ["watch", "discomfort", "strong_pain"].includes(b.level) || b.rising) return "amber";
  return "green";
}

const ICON = { red: "alert", grey: "none", blue: "ack", amber: "watch", green: "calm" };

export default function WardGrid({ beds, liveBed, simulate }) {
  return (
    <section className="ward" aria-label={simulate ? `Ward, simulated. Bed ${liveBed} demo` : `Ward. Bed ${liveBed} live, others simulated`}>
      {beds.map((b) => {
        const t = tone(b);
        const alerting = ["ALERT", "ESCALATED"].includes(b.state);
        const extra = alerting && b.headline ? b.headline.toLowerCase().replace(/\bhr\b/g, "HR")
          : b.rising ? "Early warning, rising" : b.pulse_offline ? "Pulse sensor offline" : "";
        const band = b.level !== "no_signal" && b.scale && b.scale.total !== null ? b.scale.band : "";
        return (
          <div key={b.bed} className={`tile tile-${t} ${b.live ? "tile-live" : ""}`}>
            <div className="tile-top">
              <span className="tile-bed"><small>Bed</small> {b.bed}</span>
              <span className="tile-hr">{b.hr ? `HR ${Math.round(b.hr)}` : "HR —"}</span>
              <span className={b.live ? "chip chip-live" : "chip"}>{b.simulated ? (b.live ? "DEMO" : "SIM") : "LIVE"}</span>
            </div>
            <div className="tile-state"><Icon name={ICON[t]} />{b.level === "no_signal" && !alerting ? "Unable to assess" : STATE_TEXT[b.state] || b.state}</div>
            <div className="tile-meta">
              <span>Score {b.level === "no_signal" ? "—" : (b.score ?? 0).toFixed(2)}</span>
              {b.scale && b.scale.total !== null && (
                <span>{b.scale.name} {b.scale.total}/{b.scale.max}</span>
              )}
            </div>
            {extra
              ? <div className="tile-extra">{extra}{(alerting || b.rising) && b.pulse_offline ? " · pulse sensor offline" : ""}</div>
              : <div className="tile-band">{band}</div>}
          </div>
        );
      })}
    </section>
  );
}
