"""SQLite store: feature frames (numbers only), events with reason tags, acks, baselines.
No images or audio are ever stored."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from silentsignal.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames (bed TEXT, t REAL, score REAL, level TEXT, features TEXT);
CREATE INDEX IF NOT EXISTS frames_bed_t ON frames(bed, t);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, bed TEXT, t REAL, type TEXT,
    from_state TEXT, to_state TEXT, level TEXT, score REAL, reasons TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS events_bed_t ON events(bed, t);
CREATE TABLE IF NOT EXISTS acks (id INTEGER PRIMARY KEY AUTOINCREMENT, bed TEXT, t REAL, by TEXT,
    channel TEXT, response_s REAL);
CREATE TABLE IF NOT EXISTS baselines (bed TEXT, t REAL, data TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS care (alert_id INTEGER PRIMARY KEY, bed TEXT, t REAL, actions TEXT, verdict TEXT,
    eased INTEGER, eased_after_s REAL, noted INTEGER DEFAULT 0, source TEXT);
CREATE TABLE IF NOT EXISTS bed_settings (bed TEXT, source TEXT, threshold_offset REAL, PRIMARY KEY (bed, source));
"""
EVENT_COLS = {"bed", "t", "type", "from", "to", "level", "score", "reasons"}


class Store:
    def __init__(self, path: Path | str = settings.db_path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # short timeout: when another program locks the file, the one-second ward loop must not wait for it
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=0.5)
        self._db.executescript(SCHEMA)
        cols = [r[1] for r in self._db.execute("PRAGMA table_info(baselines)")]
        if "source" not in cols:  # older databases: untagged baselines are never loaded as live
            self._db.execute("ALTER TABLE baselines ADD COLUMN source TEXT")
            self._db.commit()
        self._lock = threading.Lock()
        self._closed = False

    def add_frame(self, result: dict) -> None:
        with self._lock:
            self._db.execute("INSERT INTO frames VALUES (?,?,?,?,?)",
                             (result["bed"], result["t"], result["score"], result["level"],
                              json.dumps(result["frame"])))
            self._db.commit()

    def add_event(self, ev: dict) -> int:
        detail = {k: v for k, v in ev.items() if k not in EVENT_COLS}
        if self._closed:  # e.g. a background evidence render finishing during shutdown
            return -1
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO events (bed,t,type,from_state,to_state,level,score,reasons,detail) VALUES (?,?,?,?,?,?,?,?,?)",
                (ev["bed"], ev["t"], ev["type"], ev.get("from"), ev.get("to"), ev.get("level"), ev.get("score"),
                 json.dumps(ev.get("reasons", [])), json.dumps(detail, default=str)))
            if ev["type"] == "acknowledged":
                self._db.execute("INSERT INTO acks (bed,t,by,channel,response_s) VALUES (?,?,?,?,?)",
                                 (ev["bed"], ev["t"], ev.get("by"), ev.get("channel"), ev.get("response_s")))
            self._db.commit()
            return int(cur.lastrowid)

    def events(self, bed: str | None = None, since: float = 0, limit: int = 500) -> list[dict]:
        q = "SELECT id,bed,t,type,from_state,to_state,level,score,reasons,detail FROM events WHERE t >= ?"
        args: list = [since]
        if bed:
            q += " AND bed = ?"
            args.append(bed)
        q += " ORDER BY t DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(q, args).fetchall()
        out = []
        for r in rows:
            d = {"id": r[0], "bed": r[1], "t": r[2], "type": r[3], "from": r[4], "to": r[5], "level": r[6],
                 "score": r[7], "reasons": json.loads(r[8] or "[]")}
            d.update(json.loads(r[9] or "{}"))
            out.append(d)
        return out[::-1]

    def save_baseline(self, bed: str, t: float, data: str, source: str = "live") -> None:
        with self._lock:
            self._db.execute("INSERT INTO baselines (bed,t,data,source) VALUES (?,?,?,?)", (bed, t, data, source))
            self._db.commit()

    def latest_baseline(self, bed: str, source: str = "live") -> str | None:
        """Latest baseline recorded from `source` data (live camera/mic, never simulated frames)."""
        with self._lock:
            r = self._db.execute("SELECT data FROM baselines WHERE bed=? AND source=? ORDER BY t DESC LIMIT 1",
                                 (bed, source)).fetchone()
        return r[0] if r else None

    # ---------- care notes ("what care works") ----------
    def open_care(self, alert_id: int, bed: str, t: float, source: str) -> None:
        """One row per acknowledged alert; details and outcome are filled in later."""
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO care (alert_id, bed, t, actions, source) VALUES (?,?,?,?,?)",
                             (alert_id, bed, t, "[]", source))
            self._db.commit()

    def note_care(self, alert_id: int, actions: list[str], verdict: str | None) -> None:
        with self._lock:
            self._db.execute("UPDATE care SET actions=?, verdict=COALESCE(?, verdict), noted=1 WHERE alert_id=?",
                             (json.dumps(actions), verdict, alert_id))
            self._db.commit()

    def care_outcome(self, alert_id: int, eased: bool, eased_after_s: float | None) -> None:
        with self._lock:
            self._db.execute("UPDATE care SET eased=?, eased_after_s=? WHERE alert_id=? AND eased IS NULL",
                             (int(eased), eased_after_s, alert_id))
            self._db.commit()

    def care_rows(self, bed: str, source: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT alert_id, t, actions, verdict, eased, eased_after_s, noted FROM care "
                                    "WHERE bed=? AND source=? ORDER BY t", (bed, source)).fetchall()
        return [{"alert_id": r[0], "t": r[1], "actions": json.loads(r[2] or "[]"), "verdict": r[3], "eased": r[4],
                 "eased_after_s": r[5], "noted": bool(r[6])} for r in rows]

    def threshold_offset(self, bed: str, source: str) -> float:
        with self._lock:
            r = self._db.execute("SELECT threshold_offset FROM bed_settings WHERE bed=? AND source=?",
                                 (bed, source)).fetchone()
        return float(r[0]) if r else 0.0

    def set_threshold_offset(self, bed: str, source: str, value: float) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO bed_settings (bed, source, threshold_offset) VALUES (?,?,?)",
                             (bed, source, value))
            self._db.commit()

    def frames_between(self, bed: str, t0: float, t1: float) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT features FROM frames WHERE bed=? AND t BETWEEN ? AND ? ORDER BY t",
                                    (bed, t0, t1)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._db.close()
