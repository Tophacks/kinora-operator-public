"""Persistent operational memory (SQLite, standard library).

Stores events, operation outcomes (for learned reliability and measured durations),
failure signatures (for novelty detection), model state, deployments and recoveries.
The database is owned by the unprivileged agent user and never contains secrets.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = """
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts REAL, kind TEXT, component TEXT, summary TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS outcomes(id INTEGER PRIMARY KEY, ts REAL, op TEXT, context TEXT, success INTEGER, duration REAL, detail TEXT);
CREATE TABLE IF NOT EXISTS signatures(sig TEXT PRIMARY KEY, first_seen REAL, last_seen REAL, count INTEGER, resolved_by TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS deployments(id INTEGER PRIMARY KEY, ts REAL, app TEXT, objective TEXT, status TEXT, duration REAL, plan TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS recoveries(id INTEGER PRIMARY KEY, ts REAL, component TEXT, hypothesis TEXT, action TEXT, verdict TEXT, outcome TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ev_ts ON events(ts);
CREATE INDEX IF NOT EXISTS out_op ON outcomes(op, context);
"""


class Memory:
    def __init__(self, path: str = ":memory:"):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10, check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
        if path != ":memory:":
            os.chmod(path, 0o640)

    def _x(self, sql: str, args: Tuple = ()) -> List[tuple]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    # ---- events --------------------------------------------------------------
    def event(self, kind: str, component: str, summary: str, data: Any = None, ts: Optional[float] = None) -> None:
        self._x("INSERT INTO events(ts,kind,component,summary,data) VALUES(?,?,?,?,?)",
                (ts or time.time(), kind, component, summary[:500], json.dumps(data, default=str)[:20000]))
        self._x("DELETE FROM events WHERE id < (SELECT MAX(id) FROM events) - 20000")

    def events(self, limit: int = 100, kind: Optional[str] = None) -> List[Dict]:
        q = "SELECT ts,kind,component,summary,data FROM events"
        args: Tuple = ()
        if kind:
            q += " WHERE kind=?"
            args = (kind,)
        rows = self._x(q + " ORDER BY id DESC LIMIT ?", args + (limit,))
        return [{"ts": r[0], "kind": r[1], "component": r[2], "summary": r[3], "data": json.loads(r[4] or "null")} for r in rows]

    # ---- outcome learning --------------------------------------------------
    def outcome(self, op: str, context: str, success: bool, duration: float, detail: str = "") -> None:
        self._x("INSERT INTO outcomes(ts,op,context,success,duration,detail) VALUES(?,?,?,?,?,?)",
                (time.time(), op, context, int(bool(success)), float(duration), detail[:500]))

    def reliability(self, op: str, context: str = "", prior: Tuple[float, float] = (4.5, 0.5)) -> float:
        """Posterior mean of a Beta(prior) success rate, updated by observed outcomes (last 200)."""
        rows = self._x("SELECT success FROM outcomes WHERE op=? AND (context=? OR ?='') ORDER BY id DESC LIMIT 200",
                       (op, context, context))
        s = sum(r[0] for r in rows)
        return (prior[0] + s) / (prior[0] + prior[1] + len(rows))

    def stats(self, op: str) -> Dict[str, Any]:
        rows = self._x("SELECT success, duration FROM outcomes WHERE op=? ORDER BY id DESC LIMIT 200", (op,))
        ok = [d for s, d in rows if s]
        return {"attempts": len(rows), "successes": len(ok),
                "mean_duration_s": round(sum(ok) / len(ok), 2) if ok else None, "measured": bool(rows)}

    def recent_failures(self, op: str, within_s: float = 3600) -> int:
        return self._x("SELECT COUNT(*) FROM outcomes WHERE op=? AND success=0 AND ts>?", (op, time.time() - within_s))[0][0]

    def attempts_since(self, op_prefix: str, component: str, within_s: float) -> List[float]:
        rows = self._x("SELECT ts FROM outcomes WHERE op LIKE ? AND context=? AND ts>? ORDER BY ts",
                       (op_prefix + "%", component, time.time() - within_s))
        return [r[0] for r in rows]

    # ---- novelty -------------------------------------------------------------
    def seen(self, sig: str) -> int:
        r = self._x("SELECT count FROM signatures WHERE sig=?", (sig,))
        return r[0][0] if r else 0

    def note_signature(self, sig: str, resolved_by: Optional[str] = None) -> None:
        now = time.time()
        self._x("INSERT INTO signatures(sig,first_seen,last_seen,count,resolved_by) VALUES(?,?,?,1,?) "
                "ON CONFLICT(sig) DO UPDATE SET last_seen=excluded.last_seen, count=count+1, "
                "resolved_by=COALESCE(excluded.resolved_by, resolved_by)", (sig, now, now, resolved_by))

    def resolved_by(self, sig: str) -> Optional[str]:
        r = self._x("SELECT resolved_by FROM signatures WHERE sig=?", (sig,))
        return r[0][0] if r else None

    # ---- kv ------------------------------------------------------------------
    def put(self, k: str, v: Any) -> None:
        self._x("INSERT OR REPLACE INTO kv(k,v,ts) VALUES(?,?,?)", (k, json.dumps(v, default=str), time.time()))

    def get(self, k: str, default: Any = None) -> Any:
        r = self._x("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(r[0][0]) if r else default

    # ---- history -------------------------------------------------------------
    def deployment(self, app: str, objective: str, status: str, duration: float, plan: Any, detail: str = "") -> None:
        self._x("INSERT INTO deployments(ts,app,objective,status,duration,plan,detail) VALUES(?,?,?,?,?,?,?)",
                (time.time(), app, objective, status, duration, json.dumps(plan, default=str), detail[:2000]))

    def deployments(self, limit: int = 50) -> List[Dict]:
        rows = self._x("SELECT ts,app,objective,status,duration,detail FROM deployments ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(zip(("ts", "app", "objective", "status", "duration_s", "detail"), r)) for r in rows]

    def recovery(self, component: str, hypothesis: str, action: str, verdict: str, outcome: str, detail: Any = None) -> None:
        self._x("INSERT INTO recoveries(ts,component,hypothesis,action,verdict,outcome,detail) VALUES(?,?,?,?,?,?,?)",
                (time.time(), component, hypothesis, action, verdict, outcome, json.dumps(detail, default=str)[:4000]))

    def recoveries(self, limit: int = 50) -> List[Dict]:
        rows = self._x("SELECT ts,component,hypothesis,action,verdict,outcome FROM recoveries ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(zip(("ts", "component", "hypothesis", "action", "verdict", "outcome"), r)) for r in rows]
