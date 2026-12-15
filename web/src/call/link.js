// WebSocket to /ws that notices dead connections by itself: iOS often leaves a socket "open" after the
// phone slept or the hotspot dropped. "live" means a ward tick arrived in the last few seconds.
const STALE_MS = 6000;
const RETRY_MS = 1500;

export function openLink({ onHello, onTick, onEvent, onStatus }) {
  let ws = null;
  let live = false;
  let since = Date.now(); // last tick, or when this attempt started
  let retry = null;

  const setLive = (v) => { if (v !== live) onStatus((live = v)); };

  function connect() {
    clearTimeout(retry);
    if (ws) { ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null; ws.close(); }
    since = Date.now();
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws?client=call`);
    ws.onclose = () => {
      setLive(false);
      clearTimeout(retry);
      retry = setTimeout(connect, RETRY_MS);
    };
    ws.onmessage = (m) => {
      if (/"type": ?"(mesh|sound|pi_wave)"/.test(m.data.slice(0, 40))) return; // fast streams, not for this page
      const msg = JSON.parse(m.data);
      if (msg.type === "hello") onHello(msg);
      else if (msg.type === "event") onEvent(msg.event);
      else if (msg.type === "tick") {
        since = Date.now();
        setLive(true);
        onTick(msg);
      }
    };
  }

  function check() {
    if (Date.now() - since < STALE_MS) return;
    setLive(false);
    connect();
  }

  connect();
  setInterval(check, 1000);
  setInterval(() => ws.readyState === 1 && ws.send("ping"), 15000);
  for (const ev of ["online", "pageshow", "focus"]) window.addEventListener(ev, check);
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && check());
}

/** POST JSON with a timeout. Returns the HTTP status, or 0 when the server was not reached. */
export async function send(path, body) {
  const abort = new AbortController();
  const t = setTimeout(() => abort.abort(), 5000);
  try {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                                  body: JSON.stringify(body), signal: abort.signal });
    return r.status;
  } catch {
    return 0;
  } finally {
    clearTimeout(t);
  }
}
