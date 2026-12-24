"""Fault localisation across files: per-test coverage spectra, stack frames, recent changes and the objective.

When a language or runner has no per-test coverage, the static call graph from the failing test stands in, and the
result says so."""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .adapters import Run
from .model import Repo, is_test, protected


def ochiai(run: Run, cov: Dict[str, Set[Tuple[str, int]]]) -> Dict[Tuple[str, int], float]:
    bad = {t for t in cov if run.tests.get(t) == "fail"}
    if not bad:
        return {}
    ef: Dict[Tuple[str, int], int] = defaultdict(int)
    ep: Dict[Tuple[str, int], int] = defaultdict(int)
    for t, lines in cov.items():
        for x in lines:
            if t in bad:
                ef[x] += 1
            elif run.tests.get(t) == "pass":
                ep[x] += 1
    return {x: n / ((len(bad) * (n + ep[x])) ** .5) for x, n in ef.items()}


def static_reach(repo: Repo, run: Run) -> Dict[Tuple[str, int], float]:
    """Lines of the functions a failing test can reach by name, decaying with call distance."""
    out: Dict[Tuple[str, int], float] = {}
    for f in run.failures:
        starts: Set[str] = set()
        test_file = f.test_file or (f.id.split("::")[0] if "::" in f.id else "")
        leaf = re.split(r"::|\.| > |/", f.id)[-1].split("[")[0]
        for p, u in repo.units.items():
            hit = [s for s in u.symbols if s.name == leaf]
            for s in hit:                                    # calls inside the failing test function
                starts |= {n for n, l in u.calls if s.line <= l <= s.end}
        if test_file not in repo.units:                   # a test script: its file is only known from the stack
            test_file = next((x["file"] for x in reversed(f.frames) if is_test(x["file"])), "")
        if not starts and test_file in repo.units:
            starts = {n for n, _ in repo.units[test_file].calls}
            for p, d in repo.reach([test_file]).items():      # and the modules it loads, for calls without a clear name
                if d and not is_test(p):
                    for l in range(1, repo.units[p].lines + 1):
                        out[(p, l)] = max(out.get((p, l), 0), .5 / d)
        for p in repo.units if f.id.startswith("$ ") else ():        # a command: everything its program does
            if p in f.id.split() or p[:-3].replace("/", ".") in f.id.split():
                starts |= {n for n, _ in repo.units[p].calls}
                for l in range(1, repo.units[p].lines + 1):
                    if repo.units[p].enclosing(l) is None:
                        out[(p, l)] = max(out.get((p, l), 0), .4)
        if not starts:                                                # a documented example: the call itself
            starts = set(re.findall(r"(\w+)\(", f.id))
        seen: Set[Tuple[str, str]] = set()
        layer, depth = starts, 0
        while layer and depth < 6:
            nxt: Set[str] = set()
            for name in layer:
                for p, s in repo.definitions(name)[:6]:
                    if (p, s.qual) in seen or s.kind not in ("function", "method", "class"):
                        continue
                    seen.add((p, s.qual))
                    for l in range(s.line, s.end + 1):
                        out[(p, l)] = max(out.get((p, l), 0), .8 / (1 + .4 * depth))
                    nxt |= {n for n, l in repo.units[p].calls if s.line <= l <= s.end}
            layer, depth = nxt, depth + 1
    return out


def localise(repo: Repo, run: Run, cov: Dict[str, Set[Tuple[str, int]]], changed: Iterable[Tuple[str, int]] = (),
             words: Iterable[str] = (), top: int = 60) -> Dict[str, Any]:
    score = ochiai(run, cov)
    methods = ["Ochiai over per-test line coverage"] if score else []
    covered = {f.id for f in run.failures if f.id in cov}
    if any(f.kind == "test" and f.id not in covered for f in run.failures):
        reach = static_reach(repo, run)
        if reach:
            methods.append("static call graph from the failing tests")
        for x, s in reach.items():
            score[x] = max(score.get(x, 0), s * (.6 if covered else 1))
    for f in run.failures:
        if f.kind == "build" and f.file:
            score[(f.file, f.line)] = max(score.get((f.file, f.line), 0), 1.0)
            methods.append("compiler diagnostics")
        frames = [x for x in f.frames if not is_test(x["file"])]
        for depth, x in enumerate(reversed(frames[-6:])):
            k = (x["file"], x["line"])
            score[k] = min(1.5, score.get(k, .5) + .3 / (1 + depth))
            methods.append("stack frames")
    # tables and constants run at import, so coverage never shows them: suspect those the suspicious lines name
    seen: Set[Tuple[str, int]] = set()
    for s, (p, l) in sorted(((s, x) for x, s in score.items()), reverse=True)[:40]:
        if p not in repo.units or protected(p):
            continue
        ls = repo.text_or_empty(p).split("\n")
        for name in set(re.findall(r"[A-Za-z_]\w{2,}", ls[l - 1])) if 0 < l <= len(ls) else ():
            for q, c in repo.definitions(name, repo.units[p].language)[:3]:
                if c.kind == "constant" and (q, c.line) not in seen and (q == p or q in repo.deps.get(p, [])):
                    seen.add((q, c.line))
                    for k in range(c.line, min(c.end, c.line + 40) + 1):
                        score[(q, k)] = max(score.get((q, k), 0), .45 * s)
    if seen:
        methods.append("constants used there")
    changed = set(changed)
    if changed & set(score):
        methods.append("recent changes")
        for x in changed & set(score):
            score[x] *= 1.25
    hits = dict((p, s) for s, p in repo.search(words)) if words else {}
    ranked = []
    for (p, l), s in score.items():
        if p not in repo.units or protected(p):
            continue
        fn = repo.units[p].enclosing(l)
        if fn is not None and fn.line == l < fn.end:             # the signature is "executed" by every call
            s *= .97
        ranked.append((round(s * (1 + .15 * min(1.0, hits.get(p, 0))), 4), p, l))
    ranked.sort(key=lambda x: (-x[0], x[1], x[2]))
    files: Dict[str, float] = {}
    for s, p, _ in ranked:
        files.setdefault(p, s)
    return {"method": ", ".join(dict.fromkeys(methods)) or "none", "lines": ranked[:top],
            "top": [{"file": p, "line": l, "score": s, "in": getattr(repo.units[p].enclosing(l), "qual", None)}
                    for s, p, l in ranked[:10]],
            "files": [{"file": p, "score": s} for p, s in list(files.items())[:10]]}
