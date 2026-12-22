import { useCallback, useEffect, useRef, useState } from "react";

const HISTORY_S = 300;
const MAX_EVENTS = 400;
const STALE_MS = 6000;   // the server sends a reading every second: this long without one means something is wrong
const RETRY_MS = 1500;
// file name of the script this tab is running (empty under `make web`, the dev server)
const BUILD = document.querySelector('script[src*="/assets/index-"]')?.src.split("/").pop() || "";

/** Reload once when the server has a newer dashboard than this tab. */
function reloadIfOld(serverBuild) {
  if (!BUILD || !serverBuild || serverBuild === BUILD || sessionStorage.getItem("reloadedFor") === serverBuild) return;
  sessionStorage.setItem("reloadedFor", serverBuild); // never loop, even if the browser serves the old page again
  location.reload();
}

/** Live ward state from the /ws WebSocket (auto-reconnects).
 *  conn: "connecting" (first try) | "open" (no reading yet) | "live" (readings arrive) | "offline" (none for a while).
 *  An open socket is not enough for "live": after a Wi-Fi drop it stays open, and old values would pass for current. */
export function useWard() {
  const [conn, setConn] = useState("connecting");
  const [mode, setMode] = useState({ simulate: false, mock_apis: false, live_bed: "04" });
  const [beds, setBeds] = useState([]);
  const [live, setLive] = useState(null);
  const [history, setHistory] = useState([]);
  const [events, setEvents] = useState([]);
  const [lastTick, setLastTick] = useState(0);
  const wsRef = useRef(null);
  const connectRef = useRef(null);
  const heardRef = useRef(0);   // this browser's clock at the last reading
  // live ADC pulse waveform from the Pi: kept in a ref (50 points/s would re-render React too often)
  const waveRef = useRef({ pts: [], beats: [], clock: null });

  // face dots arrive at camera speed (30/s): also a ref, drawn on a canvas
  const meshRef = useRef({ points: null, pspi: null, fps: 0, at: 0 });
  const soundRef = useRef({ db: null, at: 0 }); // live mic level, 10/s

  useEffect(() => {
    let retry = null;
    let since = Date.now();     // last reading, or when this attempt started

    const drop = () => {
      const ws = wsRef.current;
      if (!ws) return;
      ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null;
      ws.close();
    };

    const connect = () => {
      clearTimeout(retry);
      drop();
      since = Date.now();
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws?build=${BUILD}`);
      wsRef.current = ws;
      ws.onopen = () => setConn((c) => (c === "connecting" ? "open" : c)); // "offline" stays until a reading arrives
      ws.onclose = () => {
        setConn("offline");
        clearTimeout(retry);
        retry = setTimeout(connect, RETRY_MS);
      };
      ws.onerror = () => ws.close();
      ws.onmessage = (m) => {
        const msg = JSON.parse(m.data);
        if (msg.type === "hello") {
          reloadIfOld(msg.build);
          setMode({ simulate: msg.simulate, mock_apis: msg.mock_apis, live_bed: msg.live_bed });
          setBeds(msg.beds);
          setEvents(msg.events || []);
          setHistory(msg.history || []); // server keeps the last 5 min, so a reload shows the chart at once
          waveRef.current.bed = msg.live_bed;
          waveRef.current.pts = msg.pi_wave?.pts || [];
          waveRef.current.beats = msg.pi_wave?.beats || [];
        } else if (msg.type === "mesh") {
          meshRef.current = { points: msg.points, pspi: msg.pspi, fps: msg.fps, at: performance.now() };
        } else if (msg.type === "sound") {
          soundRef.current = { ...msg, at: performance.now() };
        } else if (msg.type === "pi_wave") {
          const w = waveRef.current;
          if (w.bed && msg.bed !== w.bed) return; // the Pi belongs to the live bed
          w.pts.push(...msg.pts);
          w.beats.push(...msg.beats);
          const cut = (w.pts.at(-1)?.[0] ?? 0) - 15;
          if (w.pts.length && w.pts[0][0] < cut) w.pts = w.pts.filter((p) => p[0] >= cut);
          if (w.beats.length && w.beats[0] < cut) w.beats = w.beats.filter((b) => b >= cut);
        } else if (msg.type === "tick") {
          since = heardRef.current = Date.now();
          setConn("live");
          setBeds(msg.beds);
          setLive(msg.live);
          setLastTick(msg.t);
          // server clock - this browser's clock (smallest network delay wins), to play the waveform in server time
          const off = msg.t - Date.now() / 1000;
          const c = waveRef.current;
          c.clock = c.clock === null ? off : Math.max(off, c.clock - 0.01);
          const L = msg.live;
          setHistory((h) => {
            const next = [...h, { t: msg.t, score: L.level === "no_signal" ? null : L.score, threshold: L.threshold, rising: !!L.trend?.rising,
                                  state: L.state?.state }];
            const cut = msg.t - HISTORY_S;
            return next.filter((p) => p.t >= cut);
          });
        } else if (msg.type === "event") {
          setEvents((e) => [...e, msg.event].slice(-MAX_EVENTS));
        }
      };
    };
    connectRef.current = connect;
    connect();
    const watchdog = setInterval(() => {
      if (Date.now() - since < STALE_MS) return;
      setConn("offline");
      connect();
    }, 1000);
    const ping = setInterval(() => wsRef.current?.readyState === 1 && wsRef.current.send("ping"), 15000);
    return () => {
      clearTimeout(retry);
      clearInterval(watchdog);
      clearInterval(ping);
      drop();
    };
  }, []);

  const reconnect = useCallback(() => connectRef.current?.(), []);
  return { conn, mode, beds, live, history, events, lastTick, waveRef, meshRef, soundRef, heardRef, reconnect };
}

/** POST JSON. Never throws: returns the server's answer with `ok`, plus a readable `error` when it did not work. */
export async function post(path, body, timeoutMs = 10000) {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeoutMs);
  try {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
      signal: abort.signal,
    });
    const data = await r.json().catch(() => null); // an error page is not JSON
    if (r.ok && data && data.ok !== false) return { ...data, ok: true };
    const why = [data?.detail, data?.error].find((x) => typeof x === "string");
    return { ok: false, error: why ? why.charAt(0).toUpperCase() + why.slice(1) : `The server could not do this (${r.status}).` };
  } catch {
    return { ok: false, error: "No answer from the server. Check the connection and try again." };
  } finally {
    clearTimeout(timer);
  }
}
