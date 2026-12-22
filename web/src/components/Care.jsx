import { useState } from "react";
import { post } from "../useWard.js";
import Sheet from "./Sheet.jsx";

/** After acknowledging: what did the nurse do, and was it pain? (one tap each, all optional) */
export function CareSheet({ bed, care, onClose, onSaved }) {
  const [actions, setActions] = useState(care?.last?.actions || []);
  const [verdict, setVerdict] = useState(care?.last?.verdict || null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toggle = (a) => setActions((xs) => (xs.includes(a) ? xs.filter((x) => x !== a) : [...xs, a]));
  const pick = (v) => setVerdict((old) => (old === v && !care?.last?.verdict ? null : v)); // a second tap takes it back
  const save = async () => {
    setBusy(true);
    setError("");
    const r = await post(`/api/beds/${bed}/care`, { actions, verdict });
    if (r.ok) return onSaved();
    setBusy(false);
    setError(`Not saved. ${r.error}`); // the sheet stays open, so nothing has to be entered again
  };
  return (
    <Sheet title={`Bed ${bed} acknowledged. What did you do?`} closeLabel="Later" onClose={onClose}>
      <div className="chips" role="group" aria-label="Care given">
        {Object.entries(care?.actions || {}).map(([k, label]) => (
          <button key={k} className={`chip-btn ${actions.includes(k) ? "on" : ""}`} aria-pressed={actions.includes(k)} onClick={() => toggle(k)}>
            {label}
          </button>
        ))}
      </div>
      <h3 className="sheet-q" id="care-verdict">Was it pain?</h3>
      <div className="chips" role="group" aria-labelledby="care-verdict">
        <button className={`chip-btn ${verdict === "pain" ? "on" : ""}`} aria-pressed={verdict === "pain"}
                onClick={() => pick("pain")}>
          Yes, discomfort / pain
        </button>
        <button className={`chip-btn warn ${verdict === "false_alarm" ? "on" : ""}`} aria-pressed={verdict === "false_alarm"}
                onClick={() => pick("false_alarm")}>
          False alarm
        </button>
      </div>
      <p className="note">
        False alarm makes this bed slightly less sensitive. Every answer is saved as training data
        (feature numbers only, live mode).
      </p>
      {error && <p className="panel-error" role="alert">{error}</p>}
      <button className="btn btn-strong btn-save" disabled={busy || (!actions.length && !verdict)} onClick={save}>
        {busy ? "Saving…" : "Save care note"}
      </button>
    </Sheet>
  );
}

/** The ward's own record of which actions were followed by easing for this patient. */
export function CareCard({ bed, care }) {
  if (!care) return null;
  const st = care.stats || [];
  return (
    <section className="panel care">
      <div className="panel-head"><h2>What has helped bed {bed}</h2></div>
      {st.length === 0 ? (
        <p className="care-empty">{care.last?.noted
          ? "Care note saved. Whether it helped shows here once the signals settle."
          : "No care notes yet. After acknowledging, record what you did."}</p>
      ) : (
        <ul className="care-list">
          {st.map((d) => (
            <li key={d.action}>
              <span className="care-label">{d.label}{d.medication && <em>history only</em>}</span>
              <span className="care-bar"><i style={{ width: `${(100 * d.eased) / d.used}%` }} /></span>
              <span className="care-num">
                eased {d.eased}/{d.used}{d.median_min != null ? ` · ~${Math.round(d.median_min)} min` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="note">
        {care.false_alarms} false alarm{care.false_alarms === 1 ? "" : "s"}
        {care.threshold_offset > 0 ? ` · sensitivity −${care.threshold_offset.toFixed(2)}` : ""} · from this
        ward's notes, not advice
      </p>
    </section>
  );
}
