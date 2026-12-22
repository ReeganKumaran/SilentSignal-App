import Icon from "./Icons.jsx";
import MicMeter from "./MicMeter.jsx";

function fmt(v, d = 2) {
  return v === null || v === undefined ? "—" : Number(v).toFixed(d);
}

export default function SignalBars({ live, soundRef }) {
  const a = live.activations || {};
  const raw = live.raw || {};
  const agreeing = new Set(live.agreeing || []);
  const camera = raw.pulse_source === "camera";                 // contactless (rPPG) stand-in
  const pulseOff = !live.simulate && !live.pulse_online && !camera;
  const rows = [
    { key: "face", name: "Face", detail: `PSPI ${fmt(raw.pspi)}`,
      sub: [raw.brow_down != null && `brow ${fmt(raw.brow_down)}`, raw.eye_squint != null && `squint ${fmt(raw.eye_squint)}`,
            raw.nose_upper_lip != null && `nose/lip ${fmt(raw.nose_upper_lip)}`].filter(Boolean).join(" · ") },
    { key: "sound", name: "Pain sounds", detail: `Groan ${fmt(raw.groan)}`,
      sub: [`cry ${fmt(raw.cry)}`, `scream ${fmt(raw.scream)}`, raw.loudness_db != null && `${fmt(raw.loudness_db, 0)} dB`]
        .filter(Boolean).join(" · ") },
    { key: "movement", name: "Movement", detail: `Energy ${fmt(raw.energy)}`,
      sub: [raw.restless && "restless", raw.hand_to_torso && "hand on abdomen"].filter(Boolean).join(" · ") || "still" },
    { key: "pulse", name: "Pulse", detail: raw.bpm ? `HR ${Math.round(raw.bpm)} bpm${camera ? " · camera" : ""}` : "HR —",
      sub: camera
        ? `contactless estimate (experimental) · SNR ${fmt(raw.cam_snr, 1)} dB · finger sensor offline`
        : pulseOff
          ? "pulse sensor offline" + (raw.cam_bpm && !raw.cam_ok ? " · camera estimate not reliable" : "")
          : [raw.rmssd_ms != null && `RMSSD ${fmt(raw.rmssd_ms, 0)} ms`, raw.quality,
             raw.cam_ok && raw.cam_bpm && `camera ${Math.round(raw.cam_bpm)} bpm`].filter(Boolean).join(" · ") },
  ];
  return (
    <div className="bars">
      {rows.map((r) => {
        const v = a[r.key];
        // the activations fade over a few seconds; once the server says "no signal", don't show the old ones as current
        const gone = live.level === "no_signal" && r.key !== "pulse" && live.present?.[r.key] === false;
        const absent = v === null || v === undefined || gone;
        const off = r.key === "pulse" && pulseOff;
        return (
          <div key={r.key} className={`bar-row ${absent ? "absent" : ""} ${!absent && agreeing.has(r.key) ? "agree" : ""}`}>
            <div className="bar-head">
              <Icon name={r.key} />
              <span className="bar-name">{r.name}</span>
              {!absent && agreeing.has(r.key) && <span className="bar-tag">Contributing</span>}
              <span className="bar-detail">{off ? "Offline" : absent ? (r.key === "pulse" ? "Not used" : "Not present") : r.detail}</span>
            </div>
            <div className="bar-track" role="meter" aria-label={`${r.name} strength`} aria-valuemin={0} aria-valuemax={100}
                 aria-valuenow={absent ? 0 : Math.round(v * 100)} aria-valuetext={absent ? "no signal" : `${Math.round(v * 100)}%`}>
              <div className="bar-fill" style={{ width: `${absent ? 0 : Math.round(v * 100)}%` }} />
            </div>
            <div className="bar-sub">{absent && !off ? (r.key === "pulse" ? "ignored (quality / movement)" : "signal not present, not treated as calm") : r.sub}</div>
            {r.key === "sound" && soundRef && !live.simulate && <MicMeter soundRef={soundRef} status={live.devices?.mic} />}
          </div>
        );
      })}
    </div>
  );
}
