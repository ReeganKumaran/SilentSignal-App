function fmt(v, d = 2) {
  return v === null || v === undefined ? "—" : Number(v).toFixed(d);
}

export default function SignalBars({ live }) {
  const a = live.activations || {};
  const raw = live.raw || {};
  const agreeing = new Set(live.agreeing || []);
  const camera = raw.pulse_source === "camera";                 // contactless (rPPG) stand-in
  const pulseOff = !live.simulate && !live.pulse_online && !camera;
  const rows = [
    { key: "face", name: "FACE", detail: `PSPI ${fmt(raw.pspi)}`,
      sub: [raw.brow_down != null && `brow ${fmt(raw.brow_down)}`, raw.eye_squint != null && `squint ${fmt(raw.eye_squint)}`,
            raw.nose_upper_lip != null && `nose/lip ${fmt(raw.nose_upper_lip)}`].filter(Boolean).join(" · ") },
    { key: "sound", name: "SOUND", detail: `GROAN ${fmt(raw.groan)}`,
      sub: [`cry ${fmt(raw.cry)}`, `scream ${fmt(raw.scream)}`, raw.loudness_db != null && `${fmt(raw.loudness_db, 0)} dB`]
        .filter(Boolean).join(" · ") },
    { key: "movement", name: "MOVEMENT", detail: `ENERGY ${fmt(raw.energy)}`,
      sub: [raw.restless && "restless", raw.hand_to_torso && "hand on abdomen"].filter(Boolean).join(" · ") || "still" },
    { key: "pulse", name: "PULSE", detail: raw.bpm ? `HR ${Math.round(raw.bpm)} bpm${camera ? " · camera" : ""}` : "HR —",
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
        const absent = v === null || v === undefined;
        const off = r.key === "pulse" && pulseOff;
        return (
          <div key={r.key} className={`bar-row ${absent ? "absent" : ""} ${agreeing.has(r.key) ? "agree" : ""}`}>
            <div className="bar-head">
              <span className="label">{r.name}</span>
              <span className="mono bar-detail">{off ? "OFFLINE" : absent ? "NOT PRESENT" : r.detail}</span>
            </div>
            <div className="bar-track">
              <div className="bar-fill" style={{ width: `${absent ? 0 : Math.round(v * 100)}%` }} />
            </div>
            <div className="bar-sub mono">{absent && !off ? (r.key === "pulse" ? "ignored (quality / movement)" : "signal not present — not treated as calm") : r.sub}</div>
          </div>
        );
      })}
    </div>
  );
}
