import { useEffect, useRef, useState } from "react";

const WINDOW_S = 8;    // seconds of trace on screen
const DELAY_S = 1.2;   // play slightly behind real time so 0.5 s packets scroll smoothly
const QUALITY = { good: "GOOD SIGNAL", noisy: "NOISY", no_contact: "NO FINGER" };

/** Live pulse waveform from the Pi's ADC (ADS1115 A0), drawn like a bedside monitor. */
function Trace({ waveRef, online }) {
  const canvas = useRef(null);
  const heart = useRef(null);

  useEffect(() => {
    let raf;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const c = canvas.current;
      if (!c) return;
      const dpr = window.devicePixelRatio || 1;
      const W = c.clientWidth, H = c.clientHeight;
      if (c.width !== W * dpr || c.height !== H * dpr) { c.width = W * dpr; c.height = H * dpr; }
      const g = c.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, W, H);

      // grid
      g.strokeStyle = "rgba(22,22,20,0.07)";
      g.lineWidth = 1;
      for (let s = 0; s <= WINDOW_S; s++) {
        const x = Math.round((s / WINDOW_S) * W) + 0.5;
        g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke();
      }
      for (let k = 1; k < 4; k++) {
        const y = Math.round((k / 4) * H) + 0.5;
        g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke();
      }

      const w = waveRef.current;
      const now = Date.now() / 1000 + (w.clock ?? 0) - DELAY_S;
      const t0 = now - WINDOW_S;
      const pts = w.pts.filter((p) => p[0] >= t0 && p[0] <= now);
      if (pts.length < 2) {
        g.fillStyle = "#8b877d";
        g.font = "11px ui-monospace, Menlo, monospace";
        g.textAlign = "center";
        g.fillText(online ? "WAITING FOR WAVEFORM…" : "NO DATA FROM THE PI", W / 2, H / 2 + 4);
        return;
      }
      let lo = Infinity, hi = -Infinity;
      for (const [, v] of pts) { if (v < lo) lo = v; if (v > hi) hi = v; }
      const span = Math.max(hi - lo, 0.02);            // a flat line stays flat (no finger), not amplified noise
      const mid = (hi + lo) / 2;
      const X = (t) => ((t - t0) / WINDOW_S) * W;
      const Y = (v) => H / 2 - ((v - mid) / span) * (H * 0.8);

      // trace, with a gap where packets went missing
      g.strokeStyle = "#ff4d1f";
      g.lineWidth = 2;
      g.lineJoin = "round";
      g.beginPath();
      let prev = null;
      for (const [t, v] of pts) {
        if (prev === null || t - prev > 0.25) g.moveTo(X(t), Y(v)); else g.lineTo(X(t), Y(v));
        prev = t;
      }
      g.stroke();
      // sweep head
      const [lt, lv] = pts[pts.length - 1];
      g.fillStyle = "#ff4d1f";
      g.beginPath(); g.arc(X(lt), Y(lv), 3.5, 0, Math.PI * 2); g.fill();

      // detected beats
      g.fillStyle = "#161614";
      let lastBeat = null;
      for (const b of w.beats) {
        if (b < t0 || b > now) continue;
        g.fillRect(Math.round(X(b)) - 1, H - 9, 2, 7);
        lastBeat = b;
      }
      if (heart.current) heart.current.classList.toggle("beat", lastBeat !== null && now - lastBeat < 0.18);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [waveRef, online]);

  return (
    <div className="pi-trace">
      <canvas ref={canvas} aria-label="Live pulse waveform from the bedside sensor" />
      <span ref={heart} className="pi-heart" aria-hidden>♥</span>
    </div>
  );
}

function Stat({ label, value, unit, tone }) {
  return (
    <div className={`pi-stat ${tone || ""}`}>
      <span className="label">{label}</span>
      <span className="pi-val mono">{value ?? "—"}{value != null && unit ? <small> {unit}</small> : null}</span>
    </div>
  );
}

export default function PiPanel({ live, waveRef }) {
  const pi = live.pi || {};
  const raw = live.raw || {};
  const online = !!pi.online;
  const [, force] = useState(0);
  useEffect(() => { const id = setInterval(() => force((n) => n + 1), 1000); return () => clearInterval(id); }, []);

  const piBpm = raw.pulse_source !== "camera" ? raw.bpm : null;
  const quality = online ? raw.quality : null;
  const status = !pi.seen
    ? "PI NOT CONNECTED"
    : online ? (pi.source === "fake" ? "PI ONLINE · TEST SIGNAL" : "PI ONLINE · ADS1115 A0") : `PI OFFLINE · last seen ${Math.round(pi.last_seen_s)} s ago`;

  return (
    <section className="panel pi-panel">
      <div className="panel-head">
        <span className="label">BEDSIDE SENSOR · LIVE PULSE</span>
        <span className={`label pi-status ${online ? "on" : "off"}`}><i />{status}</span>
      </div>
      <Trace waveRef={waveRef} online={online} />
      <div className="pi-stats">
        <Stat label="HEART RATE" value={piBpm ? Math.round(piBpm) : null} unit="bpm" tone="big" />
        <Stat label="HRV (RMSSD)" value={raw.rmssd_ms != null && online ? Math.round(raw.rmssd_ms) : null} unit="ms" />
        <Stat label="SIGNAL" value={quality ? QUALITY[quality] || quality.toUpperCase() : null}
              tone={quality === "good" ? "ok" : quality ? "warn" : ""} />
        <Stat label="ADC RATE" value={online && pi.rate ? Math.round(pi.rate) : null} unit="sps" />
        <Stat label="SENSOR V" value={online && pi.dc_v != null ? pi.dc_v.toFixed(2) : null} unit="V" />
      </div>
      <div className="pi-foot mono muted">
        {!pi.seen
          ? "Start the bedside agent on the Pi (systemctl start silentsignal-pi), or `make pi-fake` to test."
          : `${pi.host || "pi"}${pi.ip ? ` · ${pi.ip}` : ""} · swing ${pi.swing_v != null ? pi.swing_v.toFixed(3) : "—"} V` +
            `${pi.errors ? ` · ${pi.errors} read errors` : ""} · trends only, never alerts on its own`}
      </div>
    </section>
  );
}
