import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE = "button:not(:disabled), select:not(:disabled), input:not(:disabled), a[href], [tabindex='0']";

/** Dialog over the dashboard. Closes on Escape or a click outside; Tab stays inside while it is open.
 *  Rendered on <body>: the grey filter on a disconnected dashboard would otherwise move it off the screen. */
export default function Sheet({ title, closeLabel = "Close", onClose, wide, children }) {
  const box = useRef(null);
  const close = useRef(onClose);
  const titleId = useId();
  close.current = onClose;
  useEffect(() => {
    const before = document.activeElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden"; // the page behind stays where it is
    box.current?.focus();
    const key = (e) => {
      if (e.key === "Escape") return close.current();
      if (e.key !== "Tab" || !box.current) return;
      const items = [...box.current.querySelectorAll(FOCUSABLE)];
      const first = items[0], last = items.at(-1);
      const at = document.activeElement;
      const outside = !box.current.contains(at) || at === box.current;
      if (e.shiftKey && (at === first || outside)) { e.preventDefault(); last?.focus(); }
      else if (!e.shiftKey && (at === last || !box.current.contains(at))) { e.preventDefault(); first?.focus(); }
    };
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("keydown", key);
      document.body.style.overflow = overflow;
      before?.focus?.();
    };
  }, []);
  return createPortal(
    <div className="sheet-backdrop" onClick={onClose}>
      <div ref={box} className={`sheet ${wide ? "sheet-wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby={titleId}
           tabIndex={-1} onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <h2 id={titleId}>{title}</h2>
          <button className="btn btn-small" onClick={onClose}>{closeLabel}</button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}
