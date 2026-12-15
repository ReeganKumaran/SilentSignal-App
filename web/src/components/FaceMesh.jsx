import { useEffect, useRef } from "react";
import SyntheticFace from "./SyntheticFace.jsx";

const STREAM_TIMEOUT_MS = 2000; // no streamed dots for this long: fall back to the once-a-second ones

/** Landmark-only preview: dots on a blank canvas, drawn at camera speed. The camera image is never sent or shown. */
function CameraMesh({ points, meshRef, simulate, devices }) {
  const canvas = useRef(null);
  const bar = useRef(null);
  const num = useRef(null);
  const rate = useRef(null);
  const msg = useRef(null);
  const cam = devices?.camera;
  const empty = simulate ? "Simulated patient, no camera" : cam === "unavailable" ? "Camera unavailable"
    : cam === "no frames" ? "Camera sends no pictures (lid closed?)" : "No face in view";
  const slow = useRef({ points, empty });
  slow.current = { points, empty };

  useEffect(() => {
    let raf;
    let drawn; // skip the redraw when nothing new has arrived
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const c = canvas.current;
      if (!c) return;
      const m = meshRef.current;
      const streaming = m.at > 0 && performance.now() - m.at < STREAM_TIMEOUT_MS;
      const pts = streaming ? m.points : slow.current.points;
      const key = pts && pts.length ? pts : slow.current.empty;
      if (key === drawn) return;
      drawn = key;
      const g = c.getContext("2d");
      g.fillStyle = "#0f2229";
      g.fillRect(0, 0, c.width, c.height);
      g.fillStyle = "#e6f4f2";
      if (key === pts) {
        for (const [x, y] of pts) {
          g.beginPath();
          g.arc(x * c.width, y * c.height, 5, 0, Math.PI * 2);
          g.fill();
        }
      }
      if (msg.current) msg.current.textContent = key === pts ? "" : key;
      const v = streaming ? m.pspi : null;
      if (bar.current) bar.current.style.width = `${Math.round(Math.min(1, v ?? 0) * 100)}%`;
      if (num.current) num.current.textContent = v == null ? "—" : v.toFixed(2);
      if (rate.current) rate.current.textContent = streaming && m.fps ? ` · ${Math.round(m.fps)} fps` : "";
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [meshRef]);

  return (
    <div className="mesh">
      <div className="mesh-view">
        <canvas ref={canvas} width="1280" height="960" role="img" aria-label="Face landmarks of the patient, dots only" />
        <span ref={msg} className="mesh-empty" />
      </div>
      <div className="mesh-pspi">
        <span>Face pain signs (PSPI)</span>
        <div className="bar-track"><div ref={bar} className="bar-fill mesh-fill" /></div>
        <span ref={num} className="num">—</span>
      </div>
      <div className="mesh-caption">Landmarks only, no video stored<span ref={rate} /></div>
    </div>
  );
}

function DemoMesh({ demo, raw }) {
  const expression = demo.face_expression;
  return (
    <div className="mesh">
      <div className="mesh-view">
        {expression !== "Out of view" ? (
          <svg viewBox="180 138 280 226" preserveAspectRatio="xMidYMid meet" role="img" aria-label={`Synthetic facial expression: ${expression}`}>
            <SyntheticFace expression={expression} raw={raw} />
          </svg>
        ) : <span className="mesh-empty">Simulated face out of view</span>}
      </div>
      <div className="mesh-caption"><b>{expression}</b> · {demo.category}<br />Synthetic landmarks, not a camera</div>
    </div>
  );
}

export default function FaceMesh(props) {
  return props.demo?.face_expression ? <DemoMesh demo={props.demo} raw={props.raw} /> : <CameraMesh {...props} />;
}
