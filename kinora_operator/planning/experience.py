"""How strategies turned out in earlier sessions (SQLite). Read before new work starts, written after each attempt.

    outcomes     (kind, context, strategy) -> discounted verified successes and failures, minutes, status
    dead_ends    (kind, context, strategy, state) that failed: the same project content, the same strategy
    predictions  what was predicted and what happened, so the predictions themselves can be judged

A success is recorded only after the engine's independent verification. Refusals, emergency stops, interruptions and
network outages say nothing about a strategy and are not recorded. Older outcomes fade (``DISCOUNT`` per new
observation), so a strategy that stopped working is demoted after a few failures. ``invalidate`` withdraws a record,
``forget`` deletes it; both are logged. States are content hashes; no file contents are stored.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

DISCOUNT = 0.85
SCHEMA = """
CREATE TABLE IF NOT EXISTS outcomes (kind TEXT, context TEXT, strategy TEXT, wins REAL DEFAULT 0, losses REAL DEFAULT 0,
  minutes REAL DEFAULT 0, trials INTEGER DEFAULT 0, updated REAL, status TEXT DEFAULT 'active',
  PRIMARY KEY (kind, context, strategy));
CREATE TABLE IF NOT EXISTS dead_ends (kind TEXT, context TEXT, strategy TEXT, state TEXT, ts REAL, detail TEXT,
  PRIMARY KEY (kind, context, strategy, state));
CREATE TABLE IF NOT EXISTS predictions (ts REAL, kind TEXT, strategy TEXT, p REAL, outcome INTEGER);
CREATE TABLE IF NOT EXISTS log (ts REAL, event TEXT, kind TEXT, context TEXT, strategy TEXT, reason TEXT);
"""


class StrategyMemory:
    def __init__(self, path: str = ":memory:", dead_end_days: float = 30.0, max_dead_ends: int = 2000) -> None:
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)      # sessions run on their own thread
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        self.dead_end_days, self.max_dead_ends = dead_end_days, max_dead_ends

    def close(self) -> None:
        self.db.close()

    def _q(self, sql: str, args: Tuple = ()) -> List[tuple]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    # ---- writing -----------------------------------------------------------------------------------------------
    def record(self, kind: str, context: str, strategy: str, verified: bool, minutes: float = 0.0, state: str = "",
               detail: str = "", predicted: Optional[float] = None) -> None:
        from ..engineering.execution import redact
        now = time.time()
        with self.lock:
            row = self.db.execute("SELECT wins,losses,minutes,trials,status FROM outcomes WHERE kind=? AND context=? AND "
                                  "strategy=?", (kind, context, strategy)).fetchone() or (0.0, 0.0, 0.0, 0, "active")
            w, l, m, n, status = row
            w, l = w * DISCOUNT + (1 if verified else 0), l * DISCOUNT + (0 if verified else 1)
            m = minutes if not n else m * DISCOUNT + minutes * (1 - DISCOUNT)
            self.db.execute("INSERT OR REPLACE INTO outcomes VALUES (?,?,?,?,?,?,?,?,?)",
                            (kind, context, strategy, w, l, m, n + 1, now, status))
            if state and not verified:
                self.db.execute("INSERT OR REPLACE INTO dead_ends VALUES (?,?,?,?,?,?)",
                                (kind, context, strategy, state, now, redact(detail)[:300]))
                self.db.execute("DELETE FROM dead_ends WHERE rowid NOT IN (SELECT rowid FROM dead_ends ORDER BY ts DESC "
                                "LIMIT ?)", (self.max_dead_ends,))
            elif state:                                   # it works on this state after all
                self.db.execute("DELETE FROM dead_ends WHERE kind=? AND context=? AND strategy=? AND state=?",
                                (kind, context, strategy, state))
            if predicted is not None:
                self.db.execute("INSERT INTO predictions VALUES (?,?,?,?,?)", (now, kind, strategy, predicted, int(verified)))
            self.db.commit()

    def _event(self, event: str, kind: str, context: str, strategy: str, reason: str) -> None:
        self.db.execute("INSERT INTO log VALUES (?,?,?,?,?,?)", (time.time(), event, kind, context, strategy, reason[:300]))

    def invalidate(self, kind: str, context: str, strategy: str, reason: str) -> bool:
        """Withdraw what was learned about a strategy: it is judged by its authored prior again until re-learned
        by hand (``forget``)."""
        with self.lock:
            n = self.db.execute("UPDATE outcomes SET status='invalid' WHERE kind=? AND context=? AND strategy=?",
                                (kind, context, strategy)).rowcount
            self.db.execute("DELETE FROM dead_ends WHERE kind=? AND context=? AND strategy=?", (kind, context, strategy))
            self._event("invalidated", kind, context, strategy, reason)
            self.db.commit()
        return bool(n)

    def forget(self, kind: str, context: Optional[str] = None, strategy: Optional[str] = None, reason: str = "") -> int:
        where, args = "kind=?", [kind]
        for col, v in (("context", context), ("strategy", strategy)):
            if v is not None:
                where, args = where + " AND %s=?" % col, args + [v]
        with self.lock:
            n = self.db.execute("DELETE FROM outcomes WHERE " + where, args).rowcount
            self.db.execute("DELETE FROM dead_ends WHERE " + where, args)
            self._event("forgotten", kind, context or "*", strategy or "*", reason)
            self.db.commit()
        return n

    # ---- reading -----------------------------------------------------------------------------------------------
    def track(self, kind: str, context: str, strategy: str) -> Tuple[float, float, Optional[float]]:
        """(wins, losses, mean minutes). Without experience in this context, what other contexts showed counts for at
        most one observation."""
        row = self._q("SELECT wins,losses,minutes FROM outcomes WHERE kind=? AND context=? AND strategy=? AND "
                      "status='active'", (kind, context, strategy))
        if row:
            return row[0]
        w, l, m = self._q("SELECT SUM(wins),SUM(losses),AVG(minutes) FROM outcomes WHERE kind=? AND strategy=? AND "
                          "context!=? AND status='active'", (kind, strategy, context))[0]
        n = (w or 0) + (l or 0)
        return (0.0, 0.0, None) if not n else (w / max(1.0, n), l / max(1.0, n), m)

    def is_dead_end(self, kind: str, context: str, strategy: str, state: str) -> bool:
        return bool(self._q("SELECT 1 FROM dead_ends WHERE kind=? AND context=? AND strategy=? AND state=? AND ts>?",
                            (kind, context, strategy, state, time.time() - self.dead_end_days * 86400)))

    def briefing(self, kinds: List[str]) -> List[str]:
        """What earlier sessions showed about the kinds of work in a new plan, in sentences for the activity log."""
        out = []
        for kind in dict.fromkeys(kinds):
            for ctx, strat, w, l, n in self._q("SELECT context,strategy,wins,losses,trials FROM outcomes WHERE kind=? AND "
                                               "status='active' ORDER BY trials DESC LIMIT 4", (kind,)):
                out.append("%s%s by “%s”: %.0f%% verified recently, %d attempt(s) on record" % (
                    kind, " (%s)" % ctx if ctx else "", strat, 100 * w / max(1e-9, w + l), n))
        return out

    def calibration(self) -> Dict[str, Any]:
        rows = self._q("SELECT p,outcome FROM predictions")
        n = len(rows)
        if not n:
            return {"n": 0}
        base = sum(o for _, o in rows) / n
        return {"n": n, "mean_predicted": round(sum(p for p, _ in rows) / n, 3), "observed": round(base, 3),
                "brier": round(sum((p - o) ** 2 for p, o in rows) / n, 4), "brier_base_rate": round(base * (1 - base), 4)}
