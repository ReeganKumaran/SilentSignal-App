import { useCallback, useEffect, useRef, useState } from "react";
import { post } from "../useWard.js";
import Sheet from "./Sheet.jsx";

const HOURS = [4, 8, 12, 24];

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch { // browsers offer the clipboard only on HTTPS or localhost; ward computers open this page over plain HTTP
    const box = document.createElement("textarea");
    box.value = text;
    box.style.cssText = "position:fixed;opacity:0";
    document.querySelector(".sheet")?.append(box); // inside the dialog, which keeps the focus
    box.select();
    const ok = document.execCommand("copy");
    box.remove();
    return ok;
  }
}

/** Handover text for the last hours, ready to copy into the ward's own notes. */
export default function SummarySheet({ onClose }) {
  const [hours, setHours] = useState(12);
  const [state, setState] = useState({ loading: true });
  const [copied, setCopied] = useState("");
  const latest = useRef(0);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    setState({ loading: true });
    setCopied("");
    const r = await post(`/api/summary?hours=${hours}`, undefined, 20000); // may wait for Gemini
    if (mine === latest.current) setState(r);
  }, [hours]);
  useEffect(() => { void load(); return () => { latest.current += 1; }; }, [load]);

  return (
    <Sheet wide title="Shift summary" onClose={onClose}>
      <div className="summary-bar">
        <label>Last{" "}
          <select className="btn btn-small" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {HOURS.map((h) => <option key={h} value={h}>{h} hours</option>)}
          </select>
        </label>
        {state.ok && <span className="summary-source">
          {state.events} event{state.events === 1 ? "" : "s"} · {state.source === "gemini" ? "written by Gemini, check before use" : "from a template"}
        </span>}
      </div>
      {state.loading && <p className="summary-wait" role="status"><span className="spinner" aria-hidden="true" />Writing the summary…</p>}
      {state.error && (
        <p className="panel-error" role="alert">{state.error} <button className="btn btn-small" onClick={load}>Try again</button></p>
      )}
      {state.ok && (
        <>
          <pre className="summary-text">{state.text}</pre>
          <div className="summary-actions">
            <button className="btn btn-strong" onClick={async () =>
              setCopied(await copy(state.text) ? "Copied." : "Could not copy. Select the text instead.")}>Copy text</button>
            <span role="status">{copied}</span>
          </div>
        </>
      )}
    </Sheet>
  );
}
