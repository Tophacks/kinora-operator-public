"""Independent, already authorized objectives side by side.

``run_parallel`` gives every subtask its own agent (own executor, own SQLite connections) and its own project folder.
What it guarantees, and what it leaves alone:

* Authorization is unchanged. Each agent asks its own ``authorize`` callback for every action, exactly as in a
  sequential run. Requests are passed on one at a time, so an owner never faces two prompts at once.
* Only disjoint folders run together. Subtasks whose folders are equal, nested or linked to one another, or that
  share a declared ``resource`` (a port, a database, a service), run one after another in the given order.
* The emergency stop reaches every worker: it is checked before a subtask starts, and by each agent as usual.
* A failure or crash of one subtask is reported for that subtask only.

Undeclared shared resources cannot be detected. Two projects that use the same database or port without saying so are
not independent: declare the resource, or run them sequentially. Memory learned by one worker becomes visible to the
others through SQLite; WAL is not enabled here, so writers wait for each other briefly.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import resources


@dataclass
class Subtask:
    id: str
    root: str
    objective: str = ""
    verify_cmd: Optional[List[str]] = None
    resources: Sequence[str] = field(default_factory=tuple)


def _overlap(a: str, b: str) -> bool:
    try:
        return os.path.commonpath([a, b]) in (a, b)
    except ValueError:                                               # different drives on Windows
        return False


def lanes(tasks: Sequence[Subtask]) -> List[List[Subtask]]:
    """Groups of subtasks that must keep their order; different groups are independent of each other."""
    groups: List[List[Subtask]] = []
    root = {id(t): os.path.normcase(os.path.realpath(t.root)) for t in tasks}
    for t in tasks:
        hit = [g for g in groups if any(_overlap(root[id(t)], root[id(o)]) or set(t.resources) & set(o.resources) for o in g)]
        for g in hit:
            groups.remove(g)
        groups.append([x for x in tasks if x is t or any(x is y for g in hit for y in g)])
    return groups


def run_parallel(tasks: Sequence[Subtask], make_agent: Callable[[], Any], workers: Optional[int] = None,
                 estop: Callable[[], bool] = lambda: False) -> Dict[str, Any]:
    """``make_agent`` builds a fresh, fully configured EngineeringAgent; it is called in the worker's own thread.
    ``workers=None`` lets performance.resources decide from the CPUs and the memory this process may use."""
    if workers is None:
        workers = resources.workers(len(tasks), resources.measure())
    if len({t.id for t in tasks}) != len(tasks):
        raise ValueError("subtask ids must be unique")
    t0 = time.monotonic()
    ask = threading.Lock()
    results: Dict[str, Dict[str, Any]] = {}

    def lane(group: List[Subtask]) -> None:
        agent = None
        try:
            for t in group:
                if estop():
                    results[t.id] = {"verified": False, "outcome": "stopped", "steps": [], "started_pids": []}
                    continue
                t1 = time.monotonic()
                try:
                    if agent is None:
                        agent = make_agent()
                        inner, own_stop = agent.authorize, agent.estop

                        def authorize(reason, action, _inner=inner):
                            with ask:
                                return _inner(reason, action)
                        agent.authorize = authorize
                        agent.estop = lambda: estop() or own_stop()
                    r = agent.solve(t.root, t.objective, verify_cmd=t.verify_cmd)
                except Exception as e:                               # one subtask must not take the others down
                    r = {"verified": False, "outcome": "crashed", "error": "%s: %s" % (type(e).__name__, e), "steps": [],
                         "started_pids": []}
                r["wall_ms"] = int((time.monotonic() - t1) * 1000)
                results[t.id] = r
        finally:
            mem = getattr(agent, "memory", None)
            if mem is not None:
                mem.close()
    groups = lanes(tasks)
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(groups) or 1)), thread_name_prefix="kinora-objective") as pool:
        for f in [pool.submit(lane, g) for g in groups]:
            f.result()
    return {"results": {t.id: results[t.id] for t in tasks}, "lanes": len(groups), "workers": min(workers, len(groups)),
            "wall_ms": int((time.monotonic() - t0) * 1000)}
