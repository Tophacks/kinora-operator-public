"""Source repair for the engineering session loop, as one callable ``(executor, project, evidence) -> Outcome``.

The loop (``engineering/loop.py``) has a hook for the moment no known mechanism is left, ``research_fix``. This object fits
it and hands over to the next one when it has nothing to offer::

    kw["research_fix"] = SourceRepair(kw.get("research_fix"), provider=provs.get("local"))

The Executor stays in charge: it says which files may be written, writes them, and its audit, backup, rollback and
emergency stop apply. Only repairs that the evidence decides are written; others are reported as a proposal."""
from __future__ import annotations

import re
import shlex
import sys
import time
from typing import Any, Callable, Dict, List, Optional

from ..util import python
from .advisor import Advisor, provider as adapt
from .repair import Repairer

TESTS = re.compile(r"\b(unittest|pytest|node --test|npm (run )?test|jest|vitest|mocha|go test|cargo test)\b")


def verification(ex: Any) -> List[str]:
    """The command the owner's objective is checked with, unless it is the test suite, which runs anyway."""
    for rec in reversed(getattr(ex, "log", [])):
        if rec.get("kind") == "check":
            ours = (sys.executable, python(), "python3")       # the installed Windows program brings its own interpreter
            argv = ["python" if a in ours else str(a) for a in rec["detail"].get("argv", [])]
            cmd = shlex.join(argv)
            return [] if not argv or TESTS.search(cmd) else [cmd]
    return []


class SourceRepair:
    def __init__(self, next_fix: Optional[Callable[..., Any]] = None, provider: Any = None, budget_s: float = 60, total_s: float = 150):
        """``provider``: an ``engineering.providers`` object for a model on this machine, or None. Remote ones are not
        used: source code would leave the machine without the owner's say."""
        self.next_fix, self.budget_s, self.left_s = next_fix, budget_s, total_s
        self.provider = provider if provider is not None and getattr(provider, "local", False) else None
        self.log: List[Dict[str, Any]] = []

    def __call__(self, ex: Any, pr: Any, ev: str) -> Any:
        out = self.repair(ex)
        if out.applied or self.next_fix is None:
            return out
        other = self.next_fix(ex, pr, ev)
        self.log += getattr(self.next_fix, "log", [])[-3:]
        if not other.applied:
            other.note = "; ".join(x for x in (out.note, other.note) if x)
            other.report = "\n".join(x for x in (out.report, other.report) if x)
        return other

    def repair(self, ex: Any) -> Any:
        from ..engineering.execution import FORBIDDEN
        from ..engineering.projskills import rewrite
        from ..engineering.skills import Outcome
        budget = min(self.budget_s, self.left_s)
        if budget < 10:
            return Outcome(False, "the time for source repair in this session is used up")
        advisor = None
        if self.provider is not None and self.provider.available()[0]:
            advisor = Advisor(adapt(self.provider))
        t0 = time.monotonic()
        r = Repairer(ex.scope, budget_s=budget, should_stop=lambda: bool(ex.estop() or getattr(ex, "interrupt", lambda: False)()),
                     allow=lambda rel: ex.classify("write", path=rel)[0] != FORBIDDEN, commands=verification(ex), advisor=advisor).repair()
        self.left_s -= time.monotonic() - t0
        self.log.append({k: r.get(k) for k in ("outcome", "confidence", "error", "elapsed_s", "candidates_tried")})
        if not r.get("ok") or not r.get("edits"):
            return Outcome(False, "no verified source repair: %s" % (r.get("error") or r.get("note") or r["outcome"]),
                           report="; ".join("%s: %s" % (f["id"], f["message"]) for f in (r.get("baseline") or {}).get("failing", [])[:5]))
        what = "; ".join(s["edit"] for s in r["steps"])
        if not r["confidence"].startswith("high"):
            # it passes the tests, but may still be wrong: a person decides
            return Outcome(False, "proposed, not written: %s (tests pass; confidence %s)" % (what, r["confidence"]),
                           report="\n".join(e["diff"] for e in r["edits"]))
        if any((ex.read(e["file"]) or "").replace("\r\n", "\n") != e["original"].replace("\r\n", "\n") for e in r["edits"]):
            return Outcome(False, "a file changed while the repair was being computed; nothing was written")
        changed: List[str] = []
        for e in r["edits"]:
            if not rewrite(ex, e["file"], e["new"]):
                return Outcome(bool(changed), "%s could not be written; %d of %d edits applied" % (e["file"], len(changed), len(r["edits"])), changed)
            changed.append(e["file"])
        return Outcome(True, "%s (verified on a fresh copy: %d checks pass; confidence %s)" % (what, r["verification"]["passed"], r["confidence"]), changed)
