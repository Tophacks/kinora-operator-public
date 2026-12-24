"""Repository-wide source model: units, symbols, dependency graph, call graph, impact and architecture.

Built statically through the language adapters. Nothing in the repository is executed."""
from __future__ import annotations

import os
import re
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ..mind.code import MAX_FILE_BYTES, _walk

TEST_PATH = re.compile(r"(^|/)(tests?|testing|__tests__|spec|specs|fixtures|testdata|e2e|__mocks__|__snapshots__)/"
                       r"|(^|/)(test_[^/]*|[^/]*_test|[^/]*_spec|conftest)\.\w+$|(^|/)tests?\.\w+$"
                       r"|\.(test|spec|e2e)\.\w+$|_test\.go$", re.I)
#: Files that decide what "the tests pass" means, plus files with their own review process.
CONFIG_PATH = re.compile(r"(^|/)(package(-lock)?\.json|pytest\.ini|tox\.ini|setup\.(cfg|py)|pyproject\.toml|noxfile\.py|"
                         r"\.coveragerc|tsconfig[^/]*\.json|jsconfig\.json|(jest|vitest|vite|babel|mocha|karma|playwright)"
                         r"[^/]*\.(config|setup)[^/]*|\.mocharc[^/]*|go\.(mod|sum|work)|Cargo\.(toml|lock)|build\.rs|"
                         r"Makefile|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|requirements[^/]*\.txt|Dockerfile)$"
                         r"|(^|/)\.[^/]+(/|$)", re.I)
SECRET_PATH = re.compile(r"(?i)(^|/)[^/]*(secret|credential|private[_-]?key|password)[^/]*$|\.(pem|pfx|key)$")


def is_test(rel: str) -> bool:
    return bool(TEST_PATH.search(rel))


def protected(rel: str) -> Optional[str]:
    """Why a repair may not edit this file, or None."""
    if os.path.isabs(rel) or ".." in rel.split("/"):
        return "outside the project"
    if is_test(rel):
        return "acceptance test or test fixture"
    if CONFIG_PATH.search(rel):
        return "build, test or dependency configuration"
    if SECRET_PATH.search(rel):
        return "credential-like file"
    return None


@dataclass
class Symbol:
    name: str
    kind: str                                   # function, method, class, interface, type, constant
    line: int
    end: int
    parent: Optional[str] = None
    params: List[str] = field(default_factory=list)
    exported: bool = True

    @property
    def qual(self) -> str:
        return "%s.%s" % (self.parent, self.name) if self.parent else self.name


@dataclass
class Import:
    module: str
    names: List[Tuple[str, str]]                # (imported name, local name); [] for a whole-module import
    line: int
    level: int = 0                              # Python relative-import level
    local: Optional[str] = None                 # local name of the module object


@dataclass
class Unit:
    path: str
    language: str
    method: str = "none"                        # ast | structural | none
    symbols: List[Symbol] = field(default_factory=list)
    imports: List[Import] = field(default_factory=list)
    calls: List[Tuple[str, int]] = field(default_factory=list)      # (called name, line)
    error: Optional[Dict[str, Any]] = None
    lines: int = 0

    def enclosing(self, line: int) -> Optional[Symbol]:
        inside = [s for s in self.symbols if s.line <= line <= s.end and s.kind in ("function", "method", "class")]
        return min(inside, key=lambda s: s.end - s.line) if inside else None


class Repo:
    """A parsed snapshot of a project directory. ``refresh`` re-reads files a repair changed."""

    def __init__(self, root: str, adapters: Optional[Iterable[Any]] = None, limit: int = 4000):
        from .adapters import ADAPTERS
        self.root = os.path.realpath(root)
        self.adapters = list(adapters if adapters is not None else ADAPTERS)
        self.files = [f for f in _walk(self.root)][:limit]
        self.by_ext = {e: a for a in self.adapters for e in a.exts}
        self.units: Dict[str, Unit] = {}
        self._texts: Dict[str, str] = {}
        self._deps: Optional[Dict[str, List[str]]] = None
        for f in self.files:
            self._load(f)

    def adapter(self, rel: str):
        return self.by_ext.get(os.path.splitext(rel)[1].lower())

    def _load(self, rel: str) -> None:
        self._texts.pop(rel, None)
        a = self.adapter(rel)
        if a is None:
            return
        try:
            self.units[rel] = a.unit(rel, self.text(rel))
        except (OSError, UnicodeError, RecursionError, ValueError) as e:
            self.units[rel] = Unit(rel, a.name, error={"msg": "%s: %s" % (type(e).__name__, e), "line": 1})

    def text(self, rel: str) -> str:
        if rel not in self._texts:
            p = os.path.join(self.root, rel)
            if os.path.getsize(p) > MAX_FILE_BYTES:
                raise ValueError("file too large to analyse")
            with open(p, encoding="utf-8") as fh:
                self._texts[rel] = fh.read()
        return self._texts[rel]

    def refresh(self, rels: Iterable[str]) -> None:
        for r in rels:
            self.units.pop(r, None)
            if os.path.exists(os.path.join(self.root, r)):
                self._load(r)
                if r not in self.files:
                    self.files.append(r)
        self._deps = None

    # ---- symbols ---------------------------------------------------------------------------------------
    def definitions(self, name: str, language: Optional[str] = None, tests: bool = False) -> List[Tuple[str, Symbol]]:
        return [(p, s) for p, u in sorted(self.units.items()) if (language is None or u.language == language)
                and (tests or not is_test(p)) for s in u.symbols if s.name == name]

    def callers(self, name: str) -> List[Tuple[str, int]]:
        return [(p, l) for p, u in sorted(self.units.items()) for n, l in u.calls if n == name]

    # ---- dependency graph -------------------------------------------------------------------------------
    @property
    def deps(self) -> Dict[str, List[str]]:
        """file -> project files it imports."""
        if self._deps is None:
            self._deps = {}
            for p, u in self.units.items():
                a = self.adapter(p)
                found: Set[str] = set()
                for im in u.imports:
                    found.update(a.resolve(self, p, im))
                self._deps[p] = sorted(found - {p})
        return self._deps

    def external(self) -> Dict[str, List[str]]:
        """imported package that is not part of the project -> files importing it."""
        out: Dict[str, Set[str]] = {}
        for p, u in self.units.items():
            a = self.adapter(p)
            for im in u.imports:
                name = a.external(self, p, im)
                if name:
                    out.setdefault(name, set()).add(p)
        return {k: sorted(v) for k, v in sorted(out.items())}

    def importers(self) -> Dict[str, List[str]]:
        rev: Dict[str, List[str]] = {}
        for p, ds in self.deps.items():
            for d in ds:
                rev.setdefault(d, []).append(p)
        return rev

    def reach(self, starts: Iterable[str], reverse: bool = False) -> Dict[str, int]:
        """Files reachable from ``starts`` with their distance (reverse: files that depend on them)."""
        g = self.importers() if reverse else self.deps
        dist = {s: 0 for s in starts}
        q = deque(dist)
        while q:
            p = q.popleft()
            for d in g.get(p, []):
                if d not in dist:
                    dist[d] = dist[p] + 1
                    q.append(d)
        return dist

    def impact(self, files: Iterable[str]) -> Dict[str, List[str]]:
        r = self.reach(files, reverse=True)
        files = set(files)
        return {"dependents": sorted(f for f in r if f not in files and not is_test(f)),
                "tests": sorted(f for f in r if is_test(f))}

    def cycles(self) -> List[List[str]]:
        """Strongly connected components with more than one file (Tarjan, iterative)."""
        index: Dict[str, int] = {}
        low: Dict[str, int] = {}
        stack: List[str] = []
        on: Set[str] = set()
        out: List[List[str]] = []
        for root in sorted(self.deps):
            if root in index:
                continue
            work = [(root, iter(self.deps.get(root, [])))]
            index[root] = low[root] = len(index)
            stack.append(root)
            on.add(root)
            while work:
                v, it = work[-1]
                w = next(it, None)
                if w is not None:
                    if w not in index:
                        index[w] = low[w] = len(index)
                        stack.append(w)
                        on.add(w)
                        work.append((w, iter(self.deps.get(w, []))))
                    elif w in on:
                        low[v] = min(low[v], index[w])
                    continue
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        comp.append(w)
                        if w == v:
                            break
                    if len(comp) > 1:
                        out.append(sorted(comp))
        return sorted(out)

    # ---- architecture -----------------------------------------------------------------------------------
    def architecture(self) -> Dict[str, Any]:
        """What an engineer wants to know first about an unfamiliar repository."""
        src = [p for p in self.units if not is_test(p)]
        rev = self.importers()
        comp = lambda p: p.rsplit("/", 1)[0] if "/" in p else "."
        parts: Dict[str, Dict[str, Any]] = {}
        for p in src:
            c = parts.setdefault(comp(p), {"files": 0, "lines": 0, "symbols": 0, "uses": Counter()})
            c["files"] += 1
            c["lines"] += self.units[p].lines
            c["symbols"] += len(self.units[p].symbols)
            for d in self.deps.get(p, []):
                if comp(d) != comp(p) and not is_test(d):
                    c["uses"][comp(d)] += 1
        for c in parts.values():
            c["uses"] = dict(c["uses"].most_common())
        entry = [p for p in src if not any(not is_test(i) for i in rev.get(p, [])) and
                 (self.adapter(p).entry_rx.search(self.text_or_empty(p)) or
                  re.search(r"(^|/)(main|app|index|server|cli|__main__|manage|wsgi)\.\w+$", p))]
        hubs = sorted(((len([i for i in rev.get(p, []) if not is_test(i)]), p) for p in src), reverse=True)
        tested = self.reach([p for p in self.units if is_test(p)])
        return {
            "languages": dict(Counter(u.language for u in self.units.values()).most_common()),
            "analysis": dict(Counter(u.method for u in self.units.values())),
            "files": len(self.units), "test_files": sum(1 for p in self.units if is_test(p)),
            "entry_points": sorted(entry)[:20],
            "components": {k: parts[k] for k in sorted(parts)},
            "core_modules": [{"file": p, "imported_by": n} for n, p in hubs[:8] if n],
            "cycles": self.cycles()[:10],
            "external_packages": {k: len(v) for k, v in self.external().items()},
            "not_reached_by_tests": sorted(p for p in src if p not in tested and self.units[p].symbols)[:40],
            "unparsed": [{"file": p, "error": u.error} for p, u in sorted(self.units.items()) if u.error][:20]}

    def text_or_empty(self, rel: str) -> str:
        try:
            return self.text(rel)
        except (OSError, UnicodeError, ValueError):
            return ""

    def documentation(self) -> str:
        """The project's own prose: README, specification and other Markdown or text documents."""
        return "\n".join(self.text_or_empty(f) for f in self.files if re.search(r"(?i)\.(md|rst|txt)$", f) and not is_test(f))[:400000]

    def search(self, words: Iterable[str]) -> List[Tuple[float, str]]:
        """Files ranked by how specifically they mention the words of an objective."""
        words = {w.lower() for w in words}
        hits: Dict[str, Set[str]] = {}
        for p, u in self.units.items():
            names = set()
            for n in [p] + [s.name for s in u.symbols]:
                names.update(x.lower() for x in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+", n))
                names.add(n.lower())
            for w in words & names:
                hits.setdefault(w, set()).add(p)
        score: Counter = Counter()
        for w, ps in hits.items():
            for p in ps:
                score[p] += 1.0 / len(ps)
        return sorted(((round(v, 3), p) for p, v in score.items()), reverse=True)

    def summary(self) -> Dict[str, Any]:
        return {"architecture": self.architecture(), "dependencies": self.deps,
                "symbols": {p: [asdict(s) for s in u.symbols] for p, u in sorted(self.units.items())}}
