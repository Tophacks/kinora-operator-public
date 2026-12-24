"""Multi-file repair by evidence, search and verification.

A repair is a sequence of small edits. After each one the project's checks and tests run in a throwaway copy, and
the edit is kept only if it moves the project forward:

    solved     every test and check passes and nothing that passed before was lost
    progress   some failures are gone, no new ones, nothing lost
    advanced   the error the edit targeted is gone and execution now stops at a different error: the usual sign of
               a second fault behind the first. Kept provisionally and undone if it leads nowhere.
    neutral    same failures; may be half of a two-place fault, so a few are retried in combination

Acceptance tests, their fixtures and the build/test configuration cannot be edited (``model.protected``). A solved
patch is replayed on a fresh copy of the original project before it is called verified.
"""
from __future__ import annotations

import difflib
import hashlib
import heapq
import os
import re
import time
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ..mind import code as mcode
from .adapters import Edit, Failure, Run
from .localize import localise
from .model import Repo, is_test, protected
from .oracle import Oracle, check
from .references import edits as reference_edits

MAX_DEPTH = 8
#: Edits with a reason of their own: the error names the correction, or the code has a known defect.
REASONED = ("evidence", "mechanism")
ASSERTION = re.compile(r"\bassert\w*!?\s*[(! ]|\bself\.assert\w+\(|\bexpect\s*\(|\bt\.(?:Error|Fatal)f?\(|\bpytest\.raises\(|\bt\.\w*(?:[eE]qual|is|same)\w*\(")


def run_project(repo: Repo, root: str, only: Optional[Iterable[str]] = None, timeout: float = 300, each: float = 0,
                checks: bool = True, tests: bool = True) -> Run:
    """Every language's checks and tests, merged."""
    total, any_tests = Run(), False
    langs = {u.language for u in repo.units.values()}
    for a in repo.adapters:
        if a.name not in langs:
            continue
        if checks:
            total.merge(a.checks(repo, root, timeout))
        if not tests:
            any_tests = True
        elif a.has_tests(repo):
            any_tests = True
            ids = [t for t in only if t in only] if only is not None else None
            total.merge(a.run(repo, root, ids, timeout, each=each))
    seen, uniq = set(), []
    for f in total.failures:                      # a compiler error reported by both the check and the test build
        if f.id not in seen:
            seen.add(f.id)
            uniq.append(f)
    total.failures = uniq
    if not any_tests:
        total.environment.append("no runnable tests found")
    return total


def fingerprint(root: str, files: Iterable[str]) -> Dict[str, str]:
    """Content hashes of the acceptance tests and configuration."""
    out = {}
    for f in files:
        if is_test(f) or protected(f):
            try:
                with open(os.path.join(root, f), "rb") as fh:
                    out[f] = hashlib.sha256(fh.read()).hexdigest()
            except OSError:
                out[f] = "missing"
    return out


class State:
    """The project after some accepted edits."""

    def __init__(self, patch: Dict[str, str], run: Run, steps: List[Dict[str, Any]], spec: int = 0,
                 cost: float = 1.0, clock: float = 0.0):
        self.patch, self.run, self.steps, self.spec = patch, run, steps, spec
        self.queue: Optional[List[Tuple[float, int, Edit]]] = None
        self.before: Optional["State"] = None      # the state the last edit was applied to
        self.cost, self.clock = cost, clock        # proportional-share scheduling of trials
        self.neutral: List[Tuple[float, int, Edit, Run]] = []
        self.loc: Dict[str, Any] = {}


class Repairer:
    def __init__(self, path: str, budget_s: float = 300, max_candidates: int = 600, words: Iterable[str] = (),
                 changed: Iterable[Tuple[str, int]] = (), should_stop: Callable[[], bool] = lambda: False,
                 emit: Callable[[str], None] = lambda m: None, allow: Callable[[str], bool] = lambda f: True,
                 proposer: Optional[Callable[[Repo, Run], Iterable[Edit]]] = None, deps: Optional[str] = None,
                 commands: Iterable[str] = (), advisor: Any = None):
        """``commands`` have to succeed as well as the tests: what the owner named as the check of this repair."""
        self.commands = list(commands)
        self.advisor, self.advised = advisor, 0    # advisor.Advisor or None: asked when rules and search have no sure answer
        self.path, self.deps = os.path.realpath(path), deps
        self.budget, self.max = budget_s, max_candidates
        self.words, self.changed = list(words), list(changed)
        self.should_stop, self.emit, self.allow, self.proposer = should_stop, emit, allow, proposer
        self.t0 = time.monotonic()
        self.tried, self.outcomes, self.seen = 0, Counter(), set()
        self.near_misses: List[Dict[str, Any]] = []
        self.oracle: Optional[Oracle] = None
        self.cov: Dict[str, Set[Tuple[str, int]]] = {}
        self.fallback: Optional[State] = None
        self.spots: Optional[Set[Tuple[str, str]]] = None

    # ---- bookkeeping
    def run(self, repo: Repo, root: str, only: Optional[Iterable[str]] = None, timeout: float = 300, each: float = 0,
            checks: bool = True, tests: bool = True) -> Run:
        """The project's checks and tests, plus the requested or documented checks that define this repair."""
        run = run_project(repo, root, only, timeout, each, checks, tests)
        if self.oracle and tests and not run.error:
            run.merge(self.oracle.run(repo, root, min(timeout, 60)))
        return run

    def left(self) -> float:
        return self.budget - (time.monotonic() - self.t0)

    def spent(self) -> bool:
        return self.left() <= 0 or self.tried >= self.max or self.should_stop()

    def _set(self, patch: Dict[str, str]) -> None:
        """Make the sandbox hold exactly original + patch."""
        touch = []
        for rel in set(self.current) | set(patch):
            new = patch.get(rel, self.original.get(rel))
            if rel not in self.original:
                self.original[rel] = self.sb.read(rel)
                new = patch.get(rel, self.original[rel])
            if self.current.get(rel, self.original[rel]) != new:
                self.sb.write(rel, new)
                touch.append(rel)
        self.current = dict(patch)
        if touch:
            self.repo.refresh(touch)

    def permitted(self, changes: Dict[str, str]) -> bool:
        for rel, text in changes.items():
            if protected(rel) or not self.allow(rel) or rel not in self.repo.files:
                return False
            if rel not in self.repo.units:        # a data file: only to make it parse again
                if rel.endswith(".json"):
                    continue
                return False
            a = self.repo.adapter(rel)
            if a.frozen_region(text) != a.frozen_region(self.original.get(rel) or self.repo.text(rel)):
                return False
        return bool(changes)

    def hardcodes(self, st: State, e: Edit) -> bool:
        """An edit that satisfies a test by spelling out its answer is not a repair: a literal changed in a function
        that ignores its parameters, or walked to the wanted value in several steps."""
        if e.kind == "model":
            return len(self.from_tests(e.changes)) > 1
        m = re.search(r"constant: (.+) -> (.+)$", e.desc)
        if not (m or e.kind == "expected-value") or not e.where[0]:
            return False
        if m and any(s["file"] == e.where[0] and s["line"] == e.where[1] and s["edit"].endswith(
                "constant: %s -> %s" % (s["edit"].split("constant: ")[-1].split(" -> ")[0], m.group(1))) for s in st.steps):
            return True
        fn = self.repo.units[e.where[0]].enclosing(e.where[1])
        params = [p for p in fn.params if p not in ("self", "cls", "this")] if fn and fn.kind in ("function", "method") else []
        if not params:
            return False
        words = Counter(re.findall(r"\w+", "\n".join(self.repo.text(e.where[0]).splitlines()[fn.line - 1:fn.end])))
        return all(words[re.sub(r"\W", "", p)] < 2 for p in params)

    def from_tests(self, changes: Dict[str, str]) -> Set[str]:
        """Values that new code spells out and that only the failing tests mention: signs of a special case."""
        lit = lambda t: set(re.findall(r"(['\"])((?:(?!\1)[^\\\n]|\\.){2,80})\1", t))
        vals = lambda t: {x for _, x in lit(t)} | {n for n in re.findall(r"(?<![\w.])\d{2,}(?:\.\d+)?|(?<![\w.])\d\.\d+", t)}
        tests = "\n".join(self.repo.text_or_empty(f) for f in {x["file"] for f in self.base.failures for x in f.frames if is_test(x["file"])}
                          | {f.test_file for f in self.base.failures if f.test_file})
        known = vals("\n".join(self.repo.text_or_empty(p) for p in self.repo.units if not is_test(p) and p not in changes)
                     + "\n".join(self.original.get(p) or self.repo.text(p) for p in changes))
        doc = self.repo.documentation()
        return {v for t in changes.values() for v in vals(t) & vals(tests) - known if v not in doc and v not in ("utf-8", "ascii", "100", "1000", "60", "3600")}

    # ---- one trial
    def trial(self, st: State, e: Edit) -> Tuple[str, Optional[Run]]:
        if not self.permitted(e.changes):
            return "forbidden", None
        patch = {**st.patch, **e.changes}
        key = hashlib.sha256(repr(sorted(patch.items())).encode()).hexdigest()
        if key in self.seen:
            return "duplicate", None
        self.seen.add(key)
        self._set(st.patch)
        errors = {r: self.repo.units[r].error for r in e.changes if r in self.repo.units}
        self._set(patch)
        for r in errors:                          # never trade a parsable file for an unparsable one
            if self.repo.units[r].error and not errors[r]:
                return "invalid", None
        if self.hardcodes(st, e):
            return "hard-coded answer", None
        self.tried += 1
        old = {f.id: f.signature() for f in st.run.failures}
        build = any(f.kind == "build" for f in st.run.failures)
        limit = self.limit or max(5.0, min(self.left(), 10 * self.base.duration_s + 4))
        if build:                                 # the compiler alone can already reject the edit
            c = self.run(self.repo, self.sb.root, None, limit, checks=True, tests=False)
            stat = {f.id: f.signature() for f in c.failures}
            known = {f.id: f.signature() for f in st.run.failures if f.kind == "build"}
            if stat and stat == {k: v for k, v in known.items() if k in stat} and len(stat) == len(known):
                return "neutral", c
        elif not self.oracle and len(self.base.tests) > len(old) and self.base.duration_s > .15:
            quick = run_project(self.repo, self.sb.root, sorted(old)[:40], limit, self.each, checks=False)
            if not quick.error and {f.id: f.signature() for f in quick.failures if f.id in old} == {
                    k: v for k, v in old.items() if k in quick.tests or k in quick.failing} and quick.failures:
                return "neutral", quick
            if any(f.kind == "build" for f in quick.failures):
                return "worse", quick
        run = self.run(self.repo, self.sb.root, None, limit, self.each, checks=build)
        if run.ok and not build:                  # tests pass: now the slower type check has to agree
            run = self.run(self.repo, self.sb.root, None, limit, self.each)
        verdict = self.judge(st, e, run)
        if verdict == "solved" and self.objection(self.repo, self.sb.root, limit):
            return "rejected by the test command", run
        return verdict, run

    @staticmethod
    def objection(repo: Repo, root: str, timeout: float) -> Optional[str]:
        langs = {u.language for u in repo.units.values()}
        return next((why for a in repo.adapters if a.name in langs for why in [a.accept(repo, root, timeout)] if why), None)

    def judge(self, st: State, e: Edit, run: Run) -> str:
        if run.error:
            return "worse"
        if self.base.passed - run.passed:
            # a test can pass only because of the compile error; the finished patch still has to pass all of them
            cured = {f.id for f in st.run.failures if f.kind == "build"} - run.failing
            fresh = {f.id for f in run.failures if f.kind == "build"} - st.run.failing
            return "advanced" if cured and not fresh and e.kind in REASONED and e.weight >= .8 else "regression"
        if run.ok:
            return "solved" if run.tests and len(run.tests) >= len(self.base.passed) else "worse"
        old, new = st.run.failing, run.failing
        gone, fresh = old - new, new - old
        if gone and not fresh:
            return "progress"
        sig_old = {f.id: f.signature() for f in st.run.failures}
        moved = [f for f in run.failures if f.id in sig_old and f.signature() != sig_old[f.id]]
        if gone and fresh:                        # the masked error became visible
            return "advanced" if e.kind in REASONED or any(f.kind == "build" for f in st.run.failures) else "neutral"
        if moved and e.kind in REASONED and any(f.type != "AssertionError" for f in st.run.failures if f.id in {m.id for m in moved}):
            before = {f.id: f for f in st.run.failures}
            if any(m.type != before[m.id].type or m.msg != before[m.id].msg for m in moved):
                return "advanced"
        return "neutral" if not moved else "changed"

    # ---- candidates
    def candidates(self, st: State) -> List[Tuple[float, int, Edit]]:
        self._set(st.patch)
        edits: Dict[str, Tuple[float, Edit]] = {}

        def offer(e: Edit, score: float) -> None:
            k = repr(sorted(e.changes.items()))
            if k in edits:
                score = max(score, edits[k][0]) + .02       # several failures point at the same edit
                e = max(edits[k][1], e, key=lambda x: (x.kind in REASONED, x.weight))
            edits[k] = (score, e)
        seen = set()
        for f in st.run.failures[:40]:
            sig = f.signature()[1:]
            if sig in seen:
                continue
            seen.add(sig)
            a = next((a for a in self.repo.adapters if a.name == f.language), None)
            try:
                for e in reference_edits(self.repo, f):
                    offer(e, e.weight)
                for e in a.evidence(self.repo, f) if a else ():
                    offer(e, e.weight)
            except (SyntaxError, ValueError, IndexError, KeyError, RecursionError) as ex:
                self.emit("evidence for %s skipped: %s" % (f.id, ex))
        if self.proposer is not None:
            for e in self.proposer(self.repo, st.run) or ():
                offer(e, e.weight)
        cov: Dict[str, Set[Tuple[str, int]]] = {}
        tests = [f for f in st.run.failures if f.kind == "test"]
        crash_only = tests and all(edits and f.type in ("ImportError", "ModuleNotFoundError", "SyntaxError", "NameError") for f in tests)
        if tests and not crash_only and not any(f.kind == "build" for f in st.run.failures):
            for a in self.repo.adapters:
                if any(f.language == a.name for f in tests):
                    cov.update(a.coverage(self.repo, self.sb.root, st.run, max(5, min(90, self.left() / 3))))
        st.loc = localise(self.repo, st.run, cov, self.changed, self.words)
        self.cov = self.cov or cov
        suspects: Dict[str, List[Tuple[float, int]]] = {}
        for s, p, l in st.loc["lines"]:
            suspects.setdefault(p, []).append((s, l))
        for p, ls in suspects.items():
            try:
                for e in self.repo.adapter(p).mechanisms(self.repo, p, [l for _, l in ls], st.run.failures):
                    near = max([s for s, l in ls if abs(l - e.where[1]) <= 3] or [.6 * max(s for s, _ in ls)])
                    offer(e, e.weight * (.55 + .45 * min(1.0, near)))
            except (SyntaxError, ValueError, IndexError, KeyError, RecursionError, AttributeError) as ex:
                self.emit("known defects of %s skipped: %s" % (p, ex))
        for s, p, l in st.loc["lines"]:
            a = self.repo.adapter(p)
            try:
                for e in a.mutants(self.repo, p, l):
                    offer(e, .9 * min(s, 1.4) * e.weight)
            except (SyntaxError, ValueError, IndexError, KeyError, RecursionError):
                continue
        for e, s in self.documented_values(st.loc["lines"][:40]):
            offer(e, .9 * min(s, 1.4) * e.weight)
        if self.oracle and self.oracle.binding or self.commands:      # deleting the statement that crashes makes a command "succeed"
            edits = {k: (s, e) for k, (s, e) in edits.items() if "remove statement" not in e.desc}
        out = [(-s, i, e) for i, (s, e) in enumerate(edits.values())]
        heapq.heapify(out)
        return out

    def documented_values(self, lines: Iterable[Tuple[float, str, int]]) -> List[Tuple[Edit, float]]:
        """The documentation states a number or a name that a suspicious line spells differently."""
        doc = self.repo.documentation()
        nums = Counter(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.]|\.\d)", re.sub(r"(?m)^\s*\d+[.)] |`{3}.*?`{3}", "", doc)))
        words = {w for w in re.findall(r"`([^`\n]{2,40})`", doc)}
        if len(nums) > 60:                        # a long manual states too many numbers to be a hint
            nums = Counter()
        out: List[Tuple[Edit, float]] = []
        for s, p, l in lines:
            text = self.repo.text(p)
            ls = text.split("\n")
            if not 0 < l <= len(ls):
                continue
            swaps = []
            for m in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", ls[l - 1]):
                swaps += [(m.start(), m.end(), m.group(0), n, .6) for n in nums if n != m.group(0) and ("." in n) == ("." in m.group(0))]
            for m in re.finditer(r"(['\"])([^'\"\n]{2,60})\1", ls[l - 1]):
                for w in words:
                    if w != m.group(2) and difflib.SequenceMatcher(None, w, m.group(2)).ratio() > .6:
                        swaps.append((m.start(2), m.end(2), m.group(2), w, .75))
            for a, b, old, new, w in swaps[:12]:
                out.append((Edit("line %d: documented value: %s -> %s" % (l, old, new), {p: "\n".join(ls[:l - 1] + [ls[l - 1][:a] + new + ls[l - 1][b:]] + ls[l:])},
                                 "mutation", w, (p, l), "the documentation states %s, the code uses %s" % (new, old)), s))
        return out

    @staticmethod
    def closeness(f: Failure) -> float:
        """How near the actual value is to the expected one (0..1)."""
        if f.actual is None or f.expected is None:
            return 0.0
        try:
            a, b = float(f.actual), float(f.expected)
            return 1 / (1 + abs(a - b))
        except ValueError:
            return difflib.SequenceMatcher(None, f.actual[:400], f.expected[:400]).ratio()

    # ---- the search
    def search(self) -> Tuple[Optional[State], State]:
        """(solved state, best state seen). Each provisional repair is a state with its own candidate queue; trials
        are shared among the live states in proportion to how much evidence stands behind them, so one weak
        half-repair cannot use up the budget."""
        first = State({}, self.base, [])
        live, best = [first], first
        while live and not self.spent():
            if self.advisor is not None and (self.tried - self.advised >= 40 or self.time_to_ask() or all(s.queue == [] for s in live)):
                found = self.ask(max(live, key=lambda s: (-len(s.run.failures), -len(s.steps))))
                if found:
                    return found, best
            st = min(live, key=lambda s: s.clock)
            if st.queue is None:
                st.queue = self.candidates(st)
                if st.spec:                       # the second half of a two-place fault is somewhere else
                    here = {(s["file"], s["line"]) for s in st.steps}
                    st.queue = [(p * (.5 if e.where in here else 1), i, e) for p, i, e in st.queue]
                    heapq.heapify(st.queue)
            if not st.queue:
                live.remove(st)
                if st.neutral and st.spec < 1 and len(st.steps) < MAX_DEPTH:
                    # half-repairs: combine the most promising neutral edits with a second edit elsewhere
                    for c, _, e, run in sorted(st.neutral, key=lambda x: (x[0], x[1]))[:10]:
                        live.append(State({**st.patch, **e.changes}, run if run.tests.keys() >= st.run.tests.keys() else st.run,
                                          st.steps + [self.step(e, "combined")], st.spec + 1, st.cost * 1.5, st.clock))
                continue
            _, _, e = heapq.heappop(st.queue)
            st.clock += st.cost
            verdict, run = self.trial(st, e)
            self.outcomes[verdict] += 1
            if run is None:
                continue
            if verdict == "solved":
                found = State({**st.patch, **e.changes}, run, st.steps + [self.step(e, verdict)], st.spec)
                found.before = st
                if not self.contradicts():
                    return found, best
                self.outcomes["passes the tests, contradicts the documentation"] += 1
                if self.fallback is None:
                    self.fallback, stop = found, (self.tried + 80, time.monotonic() + 30)
            if self.fallback is not None:         # the documentation may be the outdated side: look a little further only
                if self.tried > stop[0] or time.monotonic() > stop[1]:
                    break
                if verdict == "solved":
                    continue
            if verdict in ("progress", "advanced") and len(st.steps) < MAX_DEPTH:
                sure = e.kind in REASONED and e.weight >= .8
                nxt = State({**st.patch, **e.changes}, run, st.steps + [self.step(e, verdict)], st.spec,
                            st.cost * (.1 if sure else 2), st.clock)
                self.emit("%s: %s" % (verdict, e.desc))
                if len(run.failures) < len(best.run.failures):
                    best = nxt
                live.append(nxt)
            elif verdict in ("neutral", "changed") and e.where[0] and len(st.neutral) < 400:
                mean = lambda fs: sum(self.closeness(f) for f in fs) / max(1, len(fs))
                ran = {f.id for f in run.failures}
                gain = mean(run.failures) - mean([f for f in st.run.failures if f.id in ran])
                # an edit without any visible effect is combined only after those with one
                blind = 1 if verdict == "neutral" and e.kind == "mutation" else 0
                st.neutral.append((blind - gain, len(st.neutral), e, run))
            elif verdict == "regression" and len(self.near_misses) < 5 and len(run.failing) <= len(st.run.failing):
                self.near_misses.append({"edit": e.desc, "breaks": sorted(self.base.passed - run.passed)[:3]})
        if self.advisor is not None and self.fallback is None:
            found = self.ask(best if best.steps else first)
            if found:
                return found, best
        return self.fallback, best

    def time_to_ask(self) -> bool:
        """A model needs time to answer: ask before the search has used it up."""
        return self.advisor.left() > 0 and not self.advisor.calls and self.left() < .7 * self.budget

    def ask(self, st: State) -> Optional[State]:
        """Let the model propose a repair of ``st`` and try it like any other edit."""
        self.advised = self.tried
        while self.advisor.left() > 0 and self.left() > 8 and not self.should_stop():
            self._set(st.patch)
            self.emit("Asking the local model")
            e = self.advisor(self.repo, st.run, st.loc, self.left() - 4)
            if e is None:
                continue
            verdict, run = self.trial(st, e)
            self.outcomes["model: " + verdict] += 1
            if verdict == "solved":
                found = State({**st.patch, **e.changes}, run, st.steps + [self.step(e, verdict)], st.spec)
                found.before = st
                if not self.contradicts():
                    return found
                verdict = "it contradicts the documentation"
            self.advisor.feedback(verdict, run)
        return None

    def contradicts(self) -> List[str]:
        """Documented examples of the functions the current patch touches that the patched code does not fulfil."""
        if not self.advice:
            return []
        run = check(self.repo, self.sb.root, self.advice, 20)
        touched = {e.id for e in self.advice if e.rel in self.current}
        return [f.id + ": " + f.msg for f in run.failures if f.id not in self.unmet or f.id in touched]

    @staticmethod
    def step(e: Edit, verdict: str) -> Dict[str, Any]:
        out = Repairer._step(e, verdict)
        if e.kind == "evidence" and e.weight < .75:
            out["basis"] = "guess"                # the error says where, not what
        elif e.kind == "mechanism" and e.weight < .9:
            out["basis"] = "habit"                # often a defect, sometimes intended
        if e.cause:
            out["cause"] = e.cause
        if e.rule:
            out["rule"] = e.rule
        return out

    @staticmethod
    def _step(e: Edit, verdict: str) -> Dict[str, Any]:
        return {"kind": "repair", "file": e.where[0] or sorted(e.changes)[0], "line": e.where[1], "files": sorted(e.changes), "edit": e.desc,
                "basis": e.kind, "result": verdict, "tests_ok_after": verdict == "solved"}

    def elsewhere(self, st: State) -> State:
        """The same defect in other places. A test shows one; the mechanism says which others are equally wrong."""
        rules = {s["rule"] for s in st.steps if s.get("rule") and s["basis"] == "mechanism"}
        if not rules:
            return st
        for _ in range(12):
            self._set(st.patch)
            here = next((e for p in sorted(self.repo.units) if not protected(p) and self.allow(p)
                         and self.repo.units[p].language in {self.repo.units[s["file"]].language for s in st.steps if s["file"] in self.repo.units}
                         for e in self.repo.adapter(p).mechanisms(self.repo, p, range(1, self.repo.units[p].lines + 2), self.base.failures)
                         if e.rule in rules and e.weight >= .9 and repr(sorted(e.changes.items())) not in self.seen), None)
            if here is None or self.left() < 3 * self.base.duration_s + 2:
                break
            self.seen.add(repr(sorted(here.changes.items())))
            patch = {**st.patch, **here.changes}
            if self.permitted(here.changes) and self.passes(patch):
                before, st = st, State(patch, st.run, st.steps + [self.step(here, "same defect elsewhere")], st.spec)
                st.before = before.before
        return st

    # ---- do the tests decide?
    def passes(self, patch: Dict[str, str]) -> bool:
        self._set(patch)
        if any(self.repo.units[r].error for r in patch if r in self.repo.units):
            return False
        run = self.run(self.repo, self.sb.root, None, self.limit or max(5.0, 10 * self.base.duration_s + 4), self.each,
                       checks=any(f.kind == "build" for f in self.base.failures))
        return run.ok and not self.base.passed - run.passed and not self.contradicts()

    def behaves(self, patch: Dict[str, str], touched: Dict[str, str]) -> Optional[str]:
        """What the functions touched by ``touched`` return for the inputs the project uses and variations of them.
        None if they cannot be called on their own (methods, no literal inputs)."""
        from . import testgen
        if self.spots is None:
            self._set({})
            base = Repo(self.sb.root)
            self._set(touched)
            self.spots = {(p, n) for _, p, n in testgen.targets(self.repo, touched, base)}
        self._set(patch)
        py, js, seen = [], [], []
        for p, n in sorted(self.spots):
            if self.repo.units[p].language == "python":
                py += [[self.repo.adapter(p)._dotted(self.repo, p, p), n, repr(a)] for a in testgen._py_inputs(self.repo, n)]
            elif self.repo.units[p].language in ("javascript", "typescript"):
                js += [(p, n, a) for a in testgen._js_inputs(self.repo, n)]
        if py:
            seen += testgen._probe_py(self.sb.root, py)
        if js:
            seen += testgen._probe_js(self.sb.root, js)
        return repr([[x.get(k) for k in ("ok", "value", "raises", "slow")] for x in seen]) if seen else None

    def undecided(self, st: State) -> Dict[str, Any]:
        """Search for edits that also pass but behave differently: other repairs of the original, and changes of the
        repaired lines themselves. The fewer exist among many tried, the more the tests say about the repair."""
        stop, tried, rivals = time.monotonic() + max(2.0, min(25.0, .3 * self.left())), 0, []
        before = st.before
        if before.queue is None or not before.queue:
            before.queue = self.candidates(before)
        others: List[Tuple[str, Dict[str, str]]] = []
        while before.queue and len(others) < 24:
            _, _, e = heapq.heappop(before.queue)
            if self.permitted(e.changes) and not self.hardcodes(before, e):
                others.append((e.desc, {**before.patch, **e.changes}))
        self._set(st.patch)
        near = []
        for rel, text in st.patch.items():
            if rel not in self.repo.units:
                continue
            old, new = (self.original[rel] or "").split("\n"), text.split("\n")
            for tag, _, _, a, b in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
                if tag != "equal":
                    for l in range(a, min(b, a + 6)):
                        try:
                            near += [("after the repair, " + e.desc, {**st.patch, **e.changes}) for e in self.repo.adapter(rel).mutants(self.repo, rel, l + 1)
                                     if "wrap result" not in e.desc and "absolute" not in e.desc]       # more code for the same result is no rival
                        except (SyntaxError, ValueError, IndexError, KeyError, RecursionError):
                            pass
        near = near[::max(1, len(near) // 14)][:14]
        mix = [x for i in range(max(len(near), len(others))) for x in others[i:i + 1] + near[i:i + 1]]
        same = None
        for desc, patch in mix:
            if time.monotonic() > stop or self.should_stop():
                break
            if patch == st.patch:
                continue
            tried += 1
            if self.passes(patch):
                if same is None:
                    same = self.behaves(st.patch, st.patch) or ""
                if not same or self.behaves(patch, st.patch) != same:
                    rivals.append(desc)
        return {"tried": tried, "rivals": rivals, "checks": self.checks_on(st)}

    def checks_on(self, st: State) -> int:
        """How many assertions look at the changed functions: those of the failing tests and of the tests that cover them."""
        spots = set()
        for rel, text in st.patch.items():
            for s in st.steps if rel in self.repo.units else ():
                if s["file"] == rel:
                    fn = self.repo.units[rel].enclosing(s["line"])
                    spots |= {(rel, l) for l in (range(fn.line + 1, fn.end + 1) if fn and fn.kind != "class" else [s["line"]])}
        ids = self.base.failing | {t for t, ls in self.cov.items() if ls & spots}
        n = 0
        for i in ids:
            rel = next((p for p in self.repo.units if i.startswith(p)), None) or next((f.test_file for f in self.base.failures if f.id == i), "")
            text = self.repo.text_or_empty(rel) if rel else ""
            leaf = re.split(r"::|\.| > |/", i)[-1].split("[")[0]
            s = next((s for s in self.repo.units[rel].symbols if s.name == leaf and s.kind in ("function", "method")), None) if rel in self.repo.units else None
            if s:
                text = "\n".join(text.split("\n")[s.line - 1:s.end])
            elif rel and leaf in text:            # test("name", ...): the block that starts with the name
                at = text.index(leaf)
                nxt = re.search(r"\n\s*(?:test|it|func|fn|#\[test\])\b", text[at:])
                text = text[at:at + nxt.start()] if nxt else text[at:]
            n += max(1, len(ASSERTION.findall(text)))
        return n

    def confidence(self, st: State, rep: Dict[str, Any]) -> str:
        basis = {s["basis"] for s in rep["steps"]}
        if self.fallback is st:
            return "low: it passes the tests but contradicts the documentation: %s" % "; ".join(self.at_odds[:2])
        if basis <= {"evidence"}:
            return "high: the edit follows from the error itself"
        if basis <= {"evidence", "mechanism"}:
            return "high: a known defect was corrected in the standard way: %s" % "; ".join(
                dict.fromkeys(s["cause"] for s in rep["steps"] if s.get("cause")))
        d = self.undecided(st)
        rep["alternatives"], rep["decision"] = d["rivals"][:8], {k: d[k] if k != "rivals" else len(d[k]) for k in d}
        if "expected-value" in basis:
            return "low: a value was taken from the test's expectation"
        if d["rivals"]:
            return "low: %d other edit(s) also satisfy these tests, so the tests do not decide between them; review the intent" % len(d["rivals"])
        if rep.get("documented"):
            return "high: found by search, and the documentation's own examples confirm it (%d)" % rep["documented"]
        if "model" in basis and self.from_tests(st.patch):
            return "low: the new code spells out a value that only the test mentions"
        if d["tried"] >= 10 and d["checks"] >= 3 and len(st.steps) <= 2:
            return "high: found by search, and the tests decide: %d checks look at the changed code and none of %d other edits passes them" % (d["checks"], d["tried"])
        if "model" in basis:
            return "medium: proposed by the model; it passes the tests, but they check little (%d checks, %d other edits tried)" % (d["checks"], d["tried"])
        return "medium: found by search; no other edit that was tried satisfies the tests, but they check little (%d checks, %d edits tried)" % (d["checks"], d["tried"])

    def minimise(self, st: State) -> Dict[str, str]:
        patch = dict(st.patch)
        for rel in sorted(patch):
            if len(patch) == 1 or self.left() < 3 * self.base.duration_s:
                break
            less = {k: v for k, v in patch.items() if k != rel}
            self._set(less)
            r = self.run(self.repo, self.sb.root, None, max(20, 4 * self.base.duration_s + 10), self.each)
            if r.ok and not self.base.passed - r.passed:
                patch = less
        return patch

    def verify(self, patch: Dict[str, str], extra: Optional[Dict[str, str]] = None, times: int = 2) -> Dict[str, Any]:
        """Replay the patch on a fresh copy of the original project and run everything again."""
        with mcode.Sandbox(self.path, deps=self.deps) as sb:
            repo0 = Repo(sb.root)
            before = fingerprint(sb.root, repo0.files)
            for rel, text in {**patch, **(extra or {})}.items():
                os.makedirs(os.path.dirname(os.path.join(sb.root, rel)), exist_ok=True)
                sb.write(rel, text)
            repo = Repo(sb.root)
            runs = [self.run(repo, sb.root, None, max(60, 6 * self.base.duration_s)) for _ in range(times)]
            objection = self.objection(repo, sb.root, max(60, 6 * self.base.duration_s)) if runs[-1].ok else None
            after = fingerprint(sb.root, before)
        lost = sorted(set().union(*(self.base.passed - r.passed for r in runs)))
        same = before == after and not any(protected(r) for r in patch)
        ok = all(r.ok for r in runs) and not objection and not lost and same and len({frozenset(r.tests.items()) for r in runs}) == 1
        return {"ok": ok, "fresh_copy": True, "runs": times, "tests": len(runs[-1].tests), "passed": len(runs[-1].passed),
                "lost": lost, "acceptance_tests_unchanged": same, "protected_files_hashed": len(before),
                "level": "tests" if runs[-1].passed else "build only (the project has no runnable tests)",
                "failing": [f.brief() for r in runs for f in r.failures][:10], "error": next((r.error for r in runs if r.error), objection)}

    # ---- entry point
    def repair(self) -> Dict[str, Any]:
        rep: Dict[str, Any] = {"path": self.path, "ok": False, "steps": [], "edits": [], "applied": False}
        with mcode.Sandbox(self.path, deps=self.deps) as sb:
            self.sb, self.repo = sb, Repo(sb.root)
            self.original: Dict[str, str] = {}
            self.current: Dict[str, str] = {}
            self.each = self.limit = 0.0
            self.short = 1.0
            for a in self.repo.adapters:
                a.prepare(self.repo, sb.root)
            try:
                return self._repair(rep)
            finally:
                for a in self.repo.adapters:
                    a.release(sb.root)

    def consult(self, rep: Dict[str, Any]) -> None:
        """Add the checks the owner named, and, if the project has no tests, those its documentation contains."""
        if self.base.error or any(f.kind == "build" for f in self.base.failures) and not self.commands:
            return
        bare = not self.base.tests
        o = Oracle(self.repo, self.commands, tests=not bare)
        if o:
            run = o.run(self.repo, self.sb.root, 20)
            for f in list(run.failures):          # a server, a program that waits for input, or an example with a placeholder
                cmd = f.id[2:] if f.id.startswith("$ ") else None
                gone = f.type == "FileNotFoundError" and cmd not in self.commands and any(a in f.msg for a in (cmd or "").split()[2:])
                if cmd and (f.type in ("Timeout", "EOFError", "KeyboardInterrupt") or gone):
                    o.commands = [c for c in o.commands if c[0] != cmd]
                    run.failures.remove(f)
                    run.tests.pop(f.id, None)
                    rep.setdefault("checks_not_used", []).append("%s (%s)" % (cmd, f.type))
            if o and run.tests:
                self.oracle = o
                self.base.environment = [e for e in self.base.environment if e != "no runnable tests found"]
                self.base.merge(run)
                rep["defined_by"] = "documentation" if bare and not self.commands else "requested command"
        if not bare and o.examples:
            self.advice = o.examples
            self.unmet = {f.id for f in check(self.repo, self.sb.root, o.examples, 20).failures}

    def endless(self, root: str) -> Run:
        """The suite does not finish: limit each test, or, where the runner cannot do that, take the test files as failing."""
        self.limit = 4.0
        run = self.run(self.repo, root, None, min(60, self.budget / 3), 1.0)
        if run.error != "tests timed out":
            return run
        langs = {a.name for a in self.repo.adapters if a.has_tests(self.repo)}
        files = [p for p, u in self.repo.units.items() if u.language in langs and (is_test(p) or self.repo.adapter(p).frozen_region(self.repo.text(p)))]
        if not files or self.budget < 20:
            return run
        return Run(failures=[Failure("%s::(timeout)" % f, "test", self.repo.units[f].language, "Timeout", "the tests do not finish", test_file=f)
                             for f in files[:20]], frameworks=run.frameworks, duration_s=1.0)

    def _repair(self, rep: Dict[str, Any]) -> Dict[str, Any]:
        sb = self.sb
        self.emit("Reproducing: running the project's checks and tests in a throwaway copy")
        self.advice, self.unmet, self.at_odds = [], set(), []
        # one endless test must not use up the first run, nor a slow one be taken for endless
        self.base = self.run(self.repo, sb.root, None, min(300, max(20, self.budget / 2)), max(8.0, self.budget / 8))
        if self.base.error == "tests timed out":
            self.base = self.endless(sb.root)
        hangs = {f.id for f in self.base.failures if f.type == "TestTimeout"}
        if hangs and not self.limit:              # such a test costs its whole limit in every trial: keep the limit small
            self.limit, self.short = max(8.0, 2.0 * len(hangs) + 3 * self.base.duration_s / (1 + len(self.base.tests))), 1.5
        self.consult(rep)
        rep["baseline"] = self.base.brief()
        if self.base.error:
            return self.done(rep, "blocked", self.base.error)
        if not self.base.tests and not self.base.failures:
            return self.done(rep, "no evidence", "the project has no runnable tests and no compile errors; a failing "
                             "acceptance test is needed to define the repair")
        if self.base.ok and rep.get("defined_by") == "documentation":
            known = {"$ " + c for c, want in self.oracle.commands if want is not None} | {e.id for e in self.oracle.examples}
            unread = [f for f in self.repo.files if is_test(f) and re.search(r"\.\w+$", f) and f not in self.repo.units]
            if unread or not known & set(self.base.tests):
                return self.done(rep, "no evidence", "the documented commands run, but nothing shows that their results are right" + (
                    "; these tests cannot be run here: %s" % ", ".join(unread[:5]) if unread else ""))
        if self.base.ok:
            rep["note"] = "tests already pass; nothing to repair"
            rep["ok"] = True
            return self.done(rep, "already passing")
        again = self.base if self.limit else self.run(self.repo, sb.root, None, min(300, max(20, self.budget / 2)))
        unstable = {t for t in set(self.base.tests) | set(again.tests) if self.base.tests.get(t) != again.tests.get(t)}
        if unstable:
            rep["flaky"] = sorted(unstable)[:20]
            self.base.tests = {t: s for t, s in self.base.tests.items() if t not in unstable}
            self.base.failures = [f for f in self.base.failures if f.id not in unstable]
            if not self.base.failures:
                return self.done(rep, "flaky", "the failing tests pass on a second run; not a reproducible fault")
        self.base.duration_s = min(self.base.duration_s, again.duration_s)
        self.each = self.short if self.limit else max(2.0, min(30.0, 4 * self.base.duration_s))
        solved, best = self.search()
        st = solved or best
        loc = next((s for s in (best.loc,) if s), {})
        rep["localisation"] = {k: loc.get(k) for k in ("method", "top", "files")}
        rep["candidates_tried"], rep["outcomes"] = self.tried, dict(self.outcomes)
        if solved is None:
            rep["steps"] = best.steps
            rep["partial"] = {"fixed": sorted(self.base.failing - best.run.failing)[:20],
                              "remaining": [f.brief() for f in best.run.failures[:10]],
                              "edits": self.diffs(best.patch)} if best.steps else None
            rep["near_misses"] = self.near_misses
            why = "stopped" if self.should_stop() else "candidate limit reached" if self.tried >= self.max else \
                "time budget used" if self.left() <= 0 else "every candidate edit was tried"
            return self.done(rep, "unrepaired", "%s after %d trials; no edit makes the tests pass" % (why, self.tried))
        self.emit("Solved in the sandbox after %d trials; verifying on a fresh copy" % self.tried)
        patch = self.minimise(solved) if len(solved.patch) > 1 else solved.patch
        if solved is not self.fallback:
            solved.patch = patch
            solved = self.elsewhere(solved)
            patch = solved.patch
        rep["steps"] = [s for s in solved.steps if set(s["files"]) & set(patch)]
        rep["edits"] = self.diffs(patch)
        self.patch = patch
        rep["verification"] = self.verify(patch)
        if not rep["verification"]["ok"]:
            return self.done(rep, "unrepaired", "a candidate passed in the search but not on a fresh copy of the project")
        self._set(patch)
        if self.advice:
            run = check(self.repo, sb.root, self.advice, 20)
            self.at_odds = self.contradicts()
            rep["documented"] = len({t for t in run.passed if t in self.unmet})
        rep["alternatives"] = []
        rep["confidence"] = self.confidence(solved, rep)
        rep["ok"] = True
        return self.done(rep, "repaired")

    def diffs(self, patch: Dict[str, str]) -> List[Dict[str, str]]:
        return [{"file": r, "diff": mcode._diff(self.original[r], t, r), "new": t, "original": self.original[r]}
                for r, t in sorted(patch.items()) if t != self.original[r]]

    def done(self, rep: Dict[str, Any], outcome: str, error: Optional[str] = None) -> Dict[str, Any]:
        rep["outcome"] = outcome
        if error:
            rep["error"] = error
        rep["elapsed_s"] = round(time.monotonic() - self.t0, 2)
        return rep


def repair(path: str, **kw: Any) -> Dict[str, Any]:
    return Repairer(path, **kw).repair()
