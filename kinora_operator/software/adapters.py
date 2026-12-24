"""Language adapters: everything the engine needs to know about one language.

To support another language, subclass ``Adapter`` (or ``clike.CLike``) and call ``register``. Only ``unit`` is
required for repository understanding; ``run`` adds testing, ``coverage`` sharper localisation, ``evidence``
error-driven repairs and ``mutants`` generate-and-validate repairs. The engine works with whichever exist.
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ..mind.code import run_limited

Spectrum = Dict[str, Set[Tuple[str, int]]]


@dataclass
class Failure:
    """One failing test or one compiler diagnostic."""
    id: str
    kind: str = "test"                          # test | build
    language: str = ""
    type: str = ""                              # exception type or diagnostic code
    msg: str = ""
    file: str = ""                              # where a diagnostic points
    line: int = 0
    col: int = 0
    frames: List[Dict[str, Any]] = field(default_factory=list)       # project frames, innermost last
    expected: Optional[str] = None
    actual: Optional[str] = None
    fixes: List[Dict[str, Any]] = field(default_factory=list)        # compiler-suggested replacements
    test_file: str = ""

    def signature(self) -> Tuple:
        top = self.frames[-1] if self.frames else {}
        return (self.id, self.type, re.sub(r"0x[0-9a-f]+|(?<=line )\d+", "N", self.msg)[:300], top.get("file"),
                top.get("line"))

    def brief(self) -> Dict[str, Any]:
        top = next((f for f in reversed(self.frames)), None)
        return {"id": self.id, "kind": self.kind, "type": self.type, "message": self.msg[:240],
                "at": "%s:%s" % ((self.file, self.line) if self.file else (top["file"], top["line"]))
                if self.file or top else None}


@dataclass
class Run:
    """The outcome of the project's checks and tests."""
    tests: Dict[str, str] = field(default_factory=dict)              # id -> pass | fail | skip
    failures: List[Failure] = field(default_factory=list)
    error: Optional[str] = None                                      # could not run at all
    environment: List[str] = field(default_factory=list)             # problems no source edit can fix
    duration_s: float = 0.0
    tail: str = ""
    frameworks: List[str] = field(default_factory=list)

    @property
    def passed(self) -> Set[str]:
        return {t for t, s in self.tests.items() if s == "pass"}

    @property
    def failing(self) -> Set[str]:
        return {f.id for f in self.failures}

    @property
    def ok(self) -> bool:
        return not self.error and not self.failures

    def merge(self, other: "Run") -> "Run":
        self.tests.update(other.tests)
        self.failures += other.failures
        self.environment += other.environment
        self.frameworks += other.frameworks
        self.error = self.error or other.error
        self.duration_s = round(self.duration_s + other.duration_s, 2)
        self.tail = (self.tail + "\n" + other.tail)[-4000:]
        return self

    def brief(self) -> Dict[str, Any]:
        return {"ok": self.ok, "frameworks": self.frameworks, "tests": len(self.tests), "passed": len(self.passed),
                "failing": [f.brief() for f in self.failures[:25]], "error": self.error,
                "environment": self.environment[:10], "seconds": self.duration_s}


@dataclass
class Edit:
    desc: str
    changes: Dict[str, str]                     # rel -> full new text
    kind: str = "mutation"                      # evidence | mechanism | mutation | expected-value
    weight: float = 0.5
    where: Tuple[str, int] = ("", 0)
    cause: str = ""                             # why the code fails, where the edit rests on a known mechanism
    rule: str = ""                              # the mechanism, to look for the same defect elsewhere


class Adapter:
    name = ""
    exts: Tuple[str, ...] = ()
    entry_rx = re.compile(r"(?!)")

    # ---- understanding
    def unit(self, rel: str, text: str):
        raise NotImplementedError

    def resolve(self, repo, rel: str, imp) -> List[str]:
        return []

    def external(self, repo, rel: str, imp) -> Optional[str]:
        return None

    # ---- testing
    def prepare(self, repo, root: str) -> None:
        """Called once before a search runs the tests many times in ``root``."""

    def release(self, root: str) -> None:
        """The search in ``root`` is over."""

    def has_tests(self, repo) -> bool:
        return False

    def run(self, repo, root: str, only: Optional[Iterable[str]] = None, timeout: float = 300) -> Run:
        return Run(error="%s: running tests is not supported" % self.name)

    def checks(self, repo, root: str, timeout: float = 300) -> Run:
        """Compile or type-check without running tests."""
        return Run()

    def accept(self, repo, root: str, timeout: float = 300) -> Optional[str]:
        """Why the project's ordinary test command would still reject a project whose tests pass, or None."""
        return None

    def coverage(self, repo, root: str, run: Run, timeout: float = 120) -> Spectrum:
        return {}

    # ---- repairing
    def evidence(self, repo, failure: Failure) -> List[Edit]:
        return []

    def mechanisms(self, repo, rel: str, lines: Iterable[int], failures: Iterable[Failure]) -> List[Edit]:
        """Corrections of known defect patterns in the functions that contain ``lines``, each with its cause."""
        if self.name not in ("javascript", "typescript", "go", "rust"):
            return []
        from .brace_mechanisms import fixes
        return [Edit(d, {rel: t}, "mechanism", w, (rel, l), cause, r) for d, cause, w, l, t, r in fixes(repo, rel, lines, list(failures), self.name)]

    def mutants(self, repo, rel: str, line: int) -> List[Edit]:
        return []

    def frozen_region(self, text: str) -> str:
        """Part of a source file that is really a test (Rust ``#[cfg(test)]``); a repair may not change it."""
        return ""


def tool(name: str) -> Optional[str]:
    return shutil.which(name) or shutil.which(name + ".cmd")


def execute(argv: List[str], cwd: str, timeout: float, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Run a toolchain command: no memory cap (V8, Go and rustc reserve large address ranges), package-manager
    network access off, and none of the owner's environment variables."""
    path = [os.path.dirname(p) for p in (tool("node"), tool("go"), tool("cargo"), tool("rustc"), tool("cc")) if p]
    e = {"NPM_CONFIG_OFFLINE": "true", "GOPROXY": "off", "GOFLAGS": "-mod=mod", "CARGO_NET_OFFLINE": "true",
         "GOTOOLCHAIN": "local", "FORCE_COLOR": "0"}
    if os.name != "nt":
        e["PATH"] = ":".join(dict.fromkeys(path + ["/usr/local/bin", "/usr/bin", "/bin"]))
    elif argv and argv[0].lower().endswith((".cmd", ".bat")):
        argv = ["cmd", "/c"] + argv
    e.update(env or {})
    return run_limited(argv, cwd, timeout=max(1.0, timeout), env=e, mem_mib=0)


ADAPTERS: List[Adapter] = []


def register(adapter: Adapter) -> Adapter:
    """Add or replace the adapter of a language."""
    ADAPTERS[:] = [a for a in ADAPTERS if a.name != adapter.name] + [adapter]
    return adapter


from . import python_adapter, js_adapter, native_adapters  # noqa: E402,F401  (these register the built-in languages)
