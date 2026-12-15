import { useEffect, useRef } from "react";

const FLOOR_DB = -60, TOP_DB = -10; // quiet room .. shouting into the mic
const PROBLEM = { blocked: "Mic is muted or blocked (lid closed, or no permission)", "no audio": "Mic stopped, reconnecting…",
                  unavailable: "No microphone found", off: "Mic off" };

/** Live microphone level and what the sound model hears. Shows that the mic works even when nobody is in pain. */
export default function MicMeter({ soundRef, status }) {
  const fill = useRef(null);
  const text = useRef(null);
  const st = useRef(status);
  st.current = status;

  useEffect(() => {
    let raf, shown = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const s = soundRef.current;
      const fresh = s.at > 0 && performance.now() - s.at < 2000;
      const state = fresh ? s.status : st.current;
      const db = fresh && !PROBLEM[state] ? s.db : null;
      const target = db == null ? 0 : Math.min(1, Math.max(0, (db - FLOOR_DB) / (TOP_DB - FLOOR_DB)));
      shown = target > shown ? target : shown + (target - shown) * 0.12; // jumps up, falls slowly, like a studio meter
      if (fill.current) fill.current.style.width = `${(shown * 100).toFixed(1)}%`;
      if (text.current) {
        const line = PROBLEM[state] || (db == null ? "Waiting for the mic…"
          : `${s.heard ? `hears: ${s.heard.toLowerCase()} ${Math.round(s.heard_p * 100)}%` : "listening"}${s.mic ? ` · ${s.mic}` : ""}`);
        if (text.current.textContent !== line) text.current.textContent = line;
        text.current.classList.toggle("mic-problem", !!PROBLEM[state]);
      }
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [soundRef]);

  return (
    <div className="mic">
      <span className="mic-name">Mic</span>
      <div className="mic-track"><div ref={fill} className="mic-fill" /></div>
      <span ref={text} className="mic-text" />
    </div>
  );
}
