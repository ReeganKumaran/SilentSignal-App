import { useState } from "react";
import Icon from "./Icons.jsx";
import { PEOPLE } from "../format.js";

const ALERTS = ["alert", "escalate", "central_alarm", "acknowledged", "still_high"];
const CARE = ["acknowledged", "bedside_check", "care_noted", "recovered", "still_high", "recovery_window_ended",
              "sensitivity_adjusted"];
const FILTERS = {
  all: ["All events", () => true],
  alerts: ["Alerts and calls", (e) => ALERTS.includes(e.type) || !!e.person || !!e.action?.startsWith("call_")],
  care: ["Care and follow-up", (e) => CARE.includes(e.type)],
};

function time(t) {
  const d = new Date(t * 1000);
  const clock = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  // the first hours after midnight still show the evening before
  return d.toDateString() === new Date().toDateString() ? clock : `${d.toLocaleDateString([], { day: "numeric", month: "short" })} ${clock}`;
}

export function describe(e) {
  switch (e.type) {
    case "alert":
      return { tag: "ALERT", tone: "red", text: `${e.headline || "Discomfort"} · ${(e.reasons || []).join(", ")}` +
        (e.why ? ` (${e.why})` : "") + (e.scale ? ` · ${e.scale}` : "") + (e.care_hint ? ` · ${e.care_hint}` : "") };
    case "escalate":
      return { tag: "CALL", tone: "red", text: `Calling ${PEOPLE[e.target] || e.target}` +
        (e.minutes_since_alert ? ` · ${e.minutes_since_alert} min after alert` : "") };
    case "central_alarm":
      return { tag: "ALARM", tone: "red", text: `Central station alarm: ${e.message}` };
    case "acknowledged":
      return { tag: "ACK", tone: "blue", text: `Acknowledged by ${e.by} via ${e.channel}` +
        (e.response_s != null ? ` after ${Math.round(e.response_s)} s` : "") };
    case "bedside_check":
      return { tag: "CHECK", tone: "blue", text: `Bedside check recorded by ${e.by} · ${e.outcome.replaceAll("_", " ")}` };
    case "signal_lost":
      return { tag: "NO SIGNAL", tone: "amber", text: "Unable to assess · face, sound and movement unavailable" };
    case "signal_restored":
      return { tag: "SIGNALS", tone: "blue", text: "Monitoring signals restored" };
    case "early_warning":
      return { tag: "EARLY", tone: "amber", text: `Early warning: ${e.message}` };
    case "watch":
      return { tag: "WATCH", tone: "amber", text: (e.reasons || []).join(", ") || "score in watch band" };
    case "normal":
      return { tag: "NORMAL", tone: "green", text: "Back to normal" };
    case "recovery_start":
      return { tag: "FOLLOW-UP", tone: "blue", text: "Monitoring signal changes after acknowledgement" };
    case "recovered":
      return { tag: "BASELINE", tone: "green", text: e.message };
    case "still_high":
      return { tag: "STILL HIGH", tone: "red", text: e.message };
    case "recovery_window_ended":
      return { tag: "RECOVERY", tone: "grey", text: e.message };
    case "calibrated":
      return { tag: "BASELINE", tone: "grey", text: `Personal baseline saved (${e.frames} s of calm)` };
    case "care_noted":
      return { tag: "CARE", tone: e.verdict === "false_alarm" ? "amber" : "blue", text: `Care noted: ${e.message}` };
    case "sensitivity_adjusted":
      return { tag: "TUNED", tone: "amber", text: `Bed sensitivity: ${e.message}` };
    case "feedback_saved":
      return { tag: "LEARN", tone: "grey", text: e.message };
    case "scale_changed":
      return { tag: "SCALE", tone: "grey", text: e.message };
    case "calibration_rejected":
      return { tag: "BASELINE", tone: "red", text: e.message };
    case "calibration_started":
      return { tag: "BASELINE", tone: "grey", text: "Calibrating personal baseline (2 min, keep the patient calm)" };
    case "action": {
      const mock = e.mock ? " (mock)" : "";
      const label = {
        nurse_reason: `Alert text (${e.service})`, spoken_alert: "Spoken alert on speaker", alert_message: "Telegram alert sent",
        call_nurse_1: "Phone call to Nurse 1", call_nurse_2: "Phone call to Nurse 2", call_guardian: "Phone call to Guardian",
        guardian_voice_note: "Guardian voice note sent", ack_message: "Telegram: acknowledged", recovery_message: "Telegram: eased",
        evidence_replay: "Evidence replay ready (landmark dots + signals, no video)", evidence_sent: "Telegram: evidence clip sent",
      }[e.action] || (e.action?.startsWith("guardian_update") ? `Guardian update (${e.action.split("_").pop()}, ${e.service})` : e.action);
      return { tag: e.service?.toUpperCase() || "ACTION", tone: e.ok === false ? "red" : "ink",
               text: `${label}${mock}${e.text ? ` — “${e.text}”` : ""}${e.ok === false && e.message ? ` — ${e.message}` : ""}` };
    }
    default:
      return { tag: e.type?.toUpperCase(), tone: "grey", text: (e.reasons || []).join(", ") };
  }
}

export default function Timeline({ events, bed, allBeds, onReplay }) {
  const [filter, setFilter] = useState("all");
  const [, wanted] = FILTERS[filter];
  const shown = events
    .filter((e) => allBeds || e.bed === bed)
    .filter((e) => !allBeds || !["watch", "normal"].includes(e.type)) // keep the all-beds view readable
    .filter(wanted)
    .slice(-60)
    .reverse();
  return (
    <>
      <div className="ev-filter" role="group" aria-label="Show">
        {Object.entries(FILTERS).map(([k, [label]]) => (
          <button key={k} className={`chip-btn ${filter === k ? "on" : ""}`} aria-pressed={filter === k}
                  onClick={() => setFilter(k)}>{label}</button>
        ))}
      </div>
      <ol className="timeline" tabIndex={0} aria-label="Events, newest first">
        {shown.length === 0 && (
          <li className="ev-none">{filter === "all" ? "No events yet. Alerts, calls and care notes will appear here."
            : `No ${FILTERS[filter][0].toLowerCase()} in the last hours.`}</li>
        )}
        {shown.map((e) => {
          const d = describe(e);
          return (
            <li key={`${e.id}-${e.t}-${e.type}-${e.action || ""}`} className={`ev ev-${d.tone}`}>
              <span className="ev-time">{time(e.t)}</span>
              <span className={`ev-tag tag-${d.tone}`}>{allBeds ? `${e.bed} · ` : ""}{d.tag}</span>
              <span className="ev-text">
                {d.text}
                {e.action === "evidence_replay" && e.url && onReplay && (
                  <button className="btn btn-small btn-replay" onClick={() => onReplay(e.url)}><Icon name="play" />REPLAY</button>
                )}
              </span>
            </li>
          );
        })}
      </ol>
    </>
  );
}
