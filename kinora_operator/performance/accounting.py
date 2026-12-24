"""What one engineering objective cost: time, CPU, memory, tokens, money.

    acct = Account(os.path.join(home, "accounting.sqlite"))
    with acct.objective("repair the invoice service", router=agent.router) as o:
        result = agent.solve(root, ...)
        o.finish(result)
    acct.report()

The router's ledger already records each model call. This adds the figures it does not have (CPU time including child
processes, peak memory, split of the elapsed time) and joins both per objective. Prices are never guessed: a call whose
provider has no configured price makes the objective's cost ``None`` ("unknown"), not zero. The objective's text is
stored redacted. CPU time is process-wide: with objectives running in parallel it cannot be attributed, and the
overlapping objectives are marked ``shared``.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

from ..engineering.execution import redact

SCHEMA = """CREATE TABLE IF NOT EXISTS objectives (
  id INTEGER PRIMARY KEY, ts REAL, objective TEXT, outcome TEXT, verified INTEGER, wall_ms INTEGER, cpu_ms INTEGER,
  shared INTEGER, peak_rss_mib REAL, actions INTEGER, model_calls INTEGER, prompt_tokens INTEGER,
  completion_tokens INTEGER, model_ms INTEGER, cost_usd REAL, tier INTEGER);"""


def _cpu_ms() -> float:
    return 1000 * sum(os.times()[:4])


def peak_rss_mib() -> Optional[float]:
    """Peak resident memory of this process since it started, or None where the system does not say."""
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmHWM"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        pass
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "a", "b", "c", "d", "e", "f")]
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        c = Counters()
        c.cb = ctypes.sizeof(c)
        if k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return round(c.PeakWorkingSetSize / 2 ** 20, 1)
    return None


class _Open:
    def __init__(self) -> None:
        self.result: Dict[str, Any] = {}
        self.shared = False

    def finish(self, result: Dict[str, Any]) -> None:
        self.result = result


class Account:
    def __init__(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        self._open: set = set()

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def objective(self, text: str, router: Any = None) -> Iterator[_Open]:
        o = _Open()
        with self.lock:
            self._open.add(o)
            if len(self._open) > 1:
                for x in self._open:
                    x.shared = True
        t0, c0 = time.monotonic(), _cpu_ms()
        try:
            yield o
        finally:                                                     # an objective that crashed has a cost as well
            wall, cpu = (time.monotonic() - t0) * 1000, _cpu_ms() - c0
            calls = (0, 0, 0, 0, 0.0, 0)
            if router is not None and router.task_id:
                with router.ledger.lock:
                    calls = router.ledger.db.execute(
                        "SELECT COUNT(*), COALESCE(SUM(prompt_tokens),0), COALESCE(SUM(completion_tokens),0), "
                        "COALESCE(SUM(latency_ms),0), COALESCE(SUM(cost_usd),0), COALESCE(SUM(1-cost_known),0) "
                        "FROM calls WHERE task=?", (router.task_id,)).fetchone()
            r = o.result
            with self.lock:
                self._open.discard(o)
                self.db.execute(
                    "INSERT INTO objectives(ts,objective,outcome,verified,wall_ms,cpu_ms,shared,peak_rss_mib,actions,"
                    "model_calls,prompt_tokens,completion_tokens,model_ms,cost_usd,tier) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (time.time(), redact(text)[:300], r.get("outcome") or "no result", int(bool(r.get("verified"))),
                     round(wall), round(cpu), int(o.shared), peak_rss_mib(), int(r.get("actions") or 0), calls[0],
                     calls[1], calls[2], calls[3], None if calls[5] else round(calls[4], 6),
                     (r.get("route") or {}).get("tier_reached")))
                self.db.commit()

    def rows(self) -> list:
        cur = self.db.execute("SELECT * FROM objectives ORDER BY id")
        return [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]

    def report(self) -> Dict[str, Any]:
        rows = self.rows()
        good = sum(r["verified"] for r in rows)
        total = lambda k: sum(r[k] or 0 for r in rows)
        unknown = sum(r["cost_usd"] is None for r in rows)
        per = lambda v: round(v / good, 6) if good else None
        return {"objectives": len(rows), "verified": good, "wall_ms": total("wall_ms"), "cpu_ms": total("cpu_ms"),
                "model_calls": total("model_calls"), "prompt_tokens": total("prompt_tokens"),
                "completion_tokens": total("completion_tokens"), "model_ms": total("model_ms"),
                "cost_usd": None if unknown else round(total("cost_usd"), 6), "objectives_with_unknown_cost": unknown,
                "peak_rss_mib": max([r["peak_rss_mib"] or 0 for r in rows], default=0),
                # failed objectives are paid for too, so they belong in the price of a success
                "per_verified_objective": {"wall_ms": per(total("wall_ms")), "cpu_ms": per(total("cpu_ms")),
                                           "tokens": per(total("prompt_tokens") + total("completion_tokens")),
                                           "cost_usd": None if unknown else per(total("cost_usd"))}}
