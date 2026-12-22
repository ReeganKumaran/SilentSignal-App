import Icon from "./Icons.jsx";
import { duration, PEOPLE } from "../format.js";

export const LEVEL = { calm: "CALM", watch: "WATCH", discomfort: "DISCOMFORT CUES", strong_pain: "STRONG CUES", no_signal: "UNABLE TO ASSESS" };
const LEVEL_TEXT = { calm: "calm", watch: "watch", discomfort: "discomfort cues", strong_pain: "strong cues", no_signal: "unable to assess" };

/** "GRIMACE + MOANING" from the server, in sentence case (HR stays HR). */
function sentence(s) {
  const t = (s || "").toLowerCase().replace(/\bhr\b/g, "HR");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

const ago = (s) => `${duration(s)} ago`;

/** What the band says for each state: colour tone, icon, title, one line of plain detail. */
function reading(live, now) {
  const st = live.state?.state;
  const blind = live.level === "no_signal";
  if (st === "ALERT" || st === "ESCALATED") {
    return {
      tone: st === "ESCALATED" ? "red banner-escalated" : "red", icon: "alert",
      title: st === "ESCALATED" ? "ESCALATED" : "CHECK REQUESTED",
      lead: sentence(live.headline) || "Discomfort cues", // the reasons list next to it has the detail
      detail: [live.state?.alert_t && now ? `Requested ${ago(now - live.state.alert_t)}` : null,
               blind ? "unable to assess now, signals unavailable" : `${LEVEL_TEXT[live.level]}, confidence ${live.confidence}`]
        .filter(Boolean).join(" · "),
    };
  }
  if (blind) {
    return { tone: "grey", icon: "none", title: "UNABLE TO ASSESS", lead: "This is not “calm”",
             detail: "Face, sound and movement signals unavailable" };
  }
  if (st === "ACKNOWLEDGED" || st === "RECOVERY") {
    return { tone: "blue", icon: "ack", title: st === "ACKNOWLEDGED" ? "ACKNOWLEDGED" : "FOLLOW-UP MONITORING",
             lead: live.state?.ack_t && now ? `Calls stopped ${ago(now - live.state.ack_t)}` : "Calls stopped",
             detail: `Signals now: ${LEVEL_TEXT[live.level]}, score ${live.score.toFixed(2)}` };
  }
  const amber = st === "WATCH" || live.trend?.rising || ["watch", "discomfort", "strong_pain"].includes(live.level);
  return {
    tone: amber ? "amber" : "green", icon: amber ? "watch" : "calm",
    title: st === "WATCH" && live.level === "calm" ? "WATCH" : LEVEL[live.level],
    lead: live.headline ? sentence(live.headline) : amber ? "Watching closely" : "No check needed right now",
    detail: live.level === "calm" ? "Monitoring" : `Monitoring · confidence ${live.confidence}`,
  };
}

/** Who is called and when, with the times this server is really set to (ESCALATE_* in .env). */
function Escalation({ state, now }) {
  const contacted = new Set(state?.contacted || []);
  const active = ["ALERT", "ESCALATED"].includes(state?.state);
  const acked = ["ACKNOWLEDGED", "RECOVERY"].includes(state?.state) || (!active && state?.ack_t);
  return (
    <>
      {!active && contacted.size === 0 && <p className="chain-when">If a check is requested, calls go to</p>}
      <ol className="chain" aria-label="Escalation chain">
        {(state?.chain || []).map(({ target, after_s: after }) => {
          const called = contacted.has(target);
          const left = active && state.alert_t && now ? state.alert_t + after - now : null;
          return (
            <li key={target} className={called ? (acked ? "done" : "on") : ""}>
              <b>{PEOPLE[target] || target}</b>
              <span>{called ? (acked ? "called, stopped" : "calling")
                : left !== null ? `in ${duration(left)}` : after ? `at ${duration(after)}` : "at once"}</span>
            </li>
          );
        })}
      </ol>
    </>
  );
}

/** Bed 04 in one look: what is happening, why, and what to do. */
export default function StatusBand({ live, now, simulate, children }) {
  const r = reading(live, now);
  const st = live.state?.state;
  const alerting = st === "ALERT" || st === "ESCALATED";
  const current = live.reasons || [];
  // an alert keeps its reasons on screen even when the signals have gone since
  const past = alerting && current.length === 0 && (live.state?.alert_reasons || []).length > 0;
  const reasons = past ? live.state.alert_reasons : current;
  const rising = live.trend?.rising && !alerting && live.level !== "no_signal";

  return (
    <section className={`banner banner-${r.tone}`} aria-label={`Bed ${live.bed} status`}>
      <div className="band-what">
        <p className="band-bed">Bed {live.bed} <span>{simulate ? "simulation" : "live"}</span></p>
        <h1 className={`band-title ${r.title.length > 16 ? "long" : ""}`} role={r.tone === "grey" ? "status" : undefined}><Icon name={r.icon} />{r.title}</h1>
        <p className="band-lead">{r.lead}</p>
        <p className="band-detail">{r.detail}</p>
      </div>
      <div className="band-why">
        <h2>{past ? "Why, when the check was requested" : "Why"}</h2>
        {reasons.length === 0
          ? <p className="band-none">{live.level === "no_signal" ? "No signals to read. Check the patient and the sensors."
              : live.trend?.rising ? "Discomfort score rising." : r.tone === "amber" ? "Score in the watch band." : "No discomfort reasons."}</p>
          : <ul>{reasons.map((x) => <li key={x}>{x}</li>)}</ul>}
        {rising && (
          <p className="early">
            <b>Early warning:</b> discomfort rising, may cross the alert threshold in
            ~{Math.max(1, Math.round(live.trend.eta_min))} min (not a certainty)
          </p>
        )}
      </div>
      <div className="band-do">
        {children}
        <Escalation state={live.state} now={now} />
      </div>
    </section>
  );
}
