import { post } from "../useWard.js";

const NAMES = { painad: "PAINAD · dementia", flacc: "FLACC · children", cpot: "CPOT · ICU" };
const BAND_TONE = { "no pain signs": "green", mild: "amber", moderate: "orange", severe: "red",
                    "pain likely": "red", "pain unlikely": "green" };

function Pips({ score }) {
  if (score === null || score === undefined) return <span className="pips na mono">n/a</span>;
  return (
    <span className="pips">
      {[0, 1].map((i) => <i key={i} className={i < score ? `on s${score}` : ""} />)}
      <b className="mono">{score}</b>
    </span>
  );
}

/** Auto-estimated clinical pain scale (PAINAD / FLACC / CPOT) with every item explained. */
export default function ScalePanel({ bed, scale }) {
  if (!scale) return null;
  const tone = BAND_TONE[scale.band] || "grey";
  return (
    <section className="panel scale">
      <div className="panel-head">
        <span className="label">CLINICAL PAIN SCALE</span>
        <select className="scale-select mono" value={scale.scale}
                onChange={(e) => post(`/api/beds/${bed}/scale`, { scale: e.target.value })}>
          {Object.entries(NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <div className={`scale-total tone-${tone}`}>
        <span className="scale-num mono">{scale.name} {scale.total}<small>/{scale.max}</small></span>
        <span className="scale-band mono">{scale.band.toUpperCase()}</span>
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
      <div className="scale-note mono">
        auto-estimated from face, sound and movement · {scale.assessed}/{scale.of} items assessed · for nurse
        confirmation, not validated · does not trigger alerts
      </div>
    </section>
  );
}
