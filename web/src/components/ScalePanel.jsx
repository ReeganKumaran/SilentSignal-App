import { useEffect, useState } from "react";
import { post } from "../useWard.js";

const NAMES = { painad: "PAINAD · dementia", flacc: "FLACC · children", cpot: "CPOT · ICU" };
const BAND_TONE = { "no pain signs": "green", mild: "amber", moderate: "orange", severe: "red",
                    "pain likely": "red", "pain unlikely": "green" };

function Pips({ score }) {
  if (score === null || score === undefined) return <span className="pips na">n/a</span>;
  return (
    <span className="pips">
      {[0, 1].map((i) => <i key={i} className={i < score ? `on s${score}` : ""} />)}
      <b>{score}</b>
    </span>
  );
}

/** Auto-estimated clinical pain scale (PAINAD / FLACC / CPOT) with every item explained. */
export default function ScalePanel({ bed, scale }) {
  const [wanted, setWanted] = useState(null); // chosen here, not yet confirmed by a reading
  const [error, setError] = useState("");
  const current = scale?.scale;
  useEffect(() => { if (wanted === current) setWanted(null); }, [wanted, current]);
  if (!scale) return null;

  const choose = async (next) => {
    setError("");
    setWanted(next);
    const r = await post(`/api/beds/${bed}/scale`, { scale: next });
    if (!r.ok) { setWanted(null); setError(`Scale not changed. ${r.error}`); }
  };
  const unknown = scale.total === null || scale.total === undefined;
  return (
    <section className="panel scale" aria-busy={wanted !== null}>
      <div className="panel-head">
        <h2>Clinical pain scale</h2>
        <select className="btn btn-small" aria-label="Pain scale" value={wanted ?? current}
                onChange={(e) => choose(e.target.value)}>
          {Object.entries(NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {error && <p className="panel-error" role="alert">{error}</p>}
      <div className={`scale-total tone-${unknown ? "none" : BAND_TONE[scale.band] || "grey"}`}>
        <span className="scale-num">{scale.name} {unknown ? "—" : scale.total}<small>/{scale.max}</small></span>
        <span className="scale-band">{scale.band}</span>
      </div>
      <ol className="scale-items">
        {scale.items.map((it) => (
          <li key={it.item}>
            <span className="scale-item">{it.item}</span>
            <Pips score={it.score} />
            <span className="scale-why">{it.why}</span>
          </li>
        ))}
      </ol>
      <p className="note">
        Auto-estimated from face, sound and movement. {scale.assessed} of {scale.of} items assessed. For nurse
        confirmation, not validated. Does not trigger alerts.
      </p>
    </section>
  );
}
