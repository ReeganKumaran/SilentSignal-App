import { useState } from "react";
import { post } from "../useWard.js";

/** After acknowledging: what did the nurse do, and was it pain? (one tap each, all optional) */
export function CareSheet({ bed, care, onClose }) {
  const [actions, setActions] = useState(care?.last?.actions || []);
  const [verdict, setVerdict] = useState(care?.last?.verdict || null);
  const [busy, setBusy] = useState(false);
  const toggle = (a) => setActions((xs) => (xs.includes(a) ? xs.filter((x) => x !== a) : [...xs, a]));
  const save = async () => {
    setBusy(true);
    try {
      await post(`/api/beds/${bed}/care`, { actions, verdict });
      onClose();
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <span className="label">BED {bed} · ACKNOWLEDGED · WHAT DID YOU DO?</span>
          <button className="btn btn-small" onClick={onClose}>LATER</button>
        </div>
        <div className="chips">
          {Object.entries(care?.actions || {}).map(([k, label]) => (
            <button key={k} className={`chip-btn ${actions.includes(k) ? "on" : ""}`} onClick={() => toggle(k)}>
              {label}
            </button>
          ))}
        </div>
        <div className="label sheet-q">WAS IT PAIN?</div>
        <div className="chips">
          <button className={`chip-btn ${verdict === "pain" ? "on" : ""}`} onClick={() => setVerdict("pain")}>
            Yes, discomfort / pain
          </button>
          <button className={`chip-btn warn ${verdict === "false_alarm" ? "on" : ""}`}
                  onClick={() => setVerdict("false_alarm")}>
            False alarm
          </button>
        </div>
        <p className="sheet-note mono">
          False alarm makes this bed slightly less sensitive. Every answer is saved as training data
          (feature numbers only, live mode).
        </p>
        <button className="btn btn-save" disabled={busy || (!actions.length && !verdict)} onClick={save}>
          SAVE CARE NOTE
        </button>
      </div>
    </div>
  );
}

/** The ward's own record of which actions were followed by easing for this patient. */
export function CareCard({ bed, care }) {
  if (!care) return null;
  const st = care.stats || [];
  return (
    <div className="care">
      <span className="label">WHAT HAS HELPED BED {bed}</span>
      {st.length === 0 ? (
        <div className="muted mono care-empty">No care notes yet. After acknowledging, record what you did.</div>
      ) : (
        <ul className="care-list">
          {st.map((d) => (
            <li key={d.action}>
              <span className="care-label">{d.label}{d.medication && <em className="mono"> history only</em>}</span>
              <span className="care-bar"><i style={{ width: `${(100 * d.eased) / d.used}%` }} /></span>
              <span className="mono care-num">
                eased {d.eased}/{d.used}{d.median_min != null ? ` · ~${Math.round(d.median_min)} min` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="mono care-foot">
        {care.false_alarms} false alarm{care.false_alarms === 1 ? "" : "s"}
        {care.threshold_offset > 0 ? ` · sensitivity −${care.threshold_offset.toFixed(2)}` : ""} · from this
        ward's notes, not advice
      </div>
    </div>
  );
}
