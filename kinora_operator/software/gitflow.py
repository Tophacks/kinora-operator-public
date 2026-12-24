"""Git: diff analysis and isolated branch-based development.

Repairs are developed on a new branch in a separate worktree. The owner's checkout, index, current branch and
uncommitted work are never written. Hooks, signing and file-system monitors are off, and nothing is pushed."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .model import CONFIG_PATH, Repo, is_test

SAFE = ["-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "commit.gpgsign=false",
        "-c", "core.quotepath=false"]


def git(repo: str, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git"] + SAFE + ["-C", repo] + list(args), capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace", env=env, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def state(path: str) -> Dict[str, Any]:
    """Repository state. ``prefix`` is the project's folder inside a larger repository."""
    st: Dict[str, Any] = {"git": False}
    try:
        r = git(path, "rev-parse", "--show-toplevel", "--show-prefix")
        if r.returncode != 0:
            return st
        lines = r.stdout.split("\n")
        st.update(git=True, top=lines[0], prefix=lines[1] if len(lines) > 1 else "")
        head = git(path, "rev-parse", "--verify", "-q", "HEAD")
        st["head"] = head.stdout.strip() or None
        st["branch"] = git(path, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip() or "(detached)"
        out = git(path, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--", ".").stdout
        dirty, items = [], out.split("\0")
        i = 0
        while i < len(items):
            if items[i]:
                dirty.append(items[i][3:])
                i += items[i][0] in "RC"                    # a rename is followed by its old name
            i += 1
        pre = st["prefix"]
        st["uncommitted"] = [d[len(pre):] if d.startswith(pre) else d for d in dirty]
    except (OSError, subprocess.SubprocessError):
        pass
    return st


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_diff(text: str) -> Dict[str, Dict[str, Any]]:
    """Unified diff -> {file: {status, added: [line], removed: [(old line, text)]}} (line numbers of the new side)."""
    out: Dict[str, Dict[str, Any]] = {}
    cur: Optional[Dict[str, Any]] = None
    old = new = left_old = left_new = 0
    for line in text.split("\n"):
        if left_old > 0 or left_new > 0:                    # inside a hunk: content may itself look like a header
            if line.startswith("+"):
                cur["added"].append(new)
                new, left_new = new + 1, left_new - 1
            elif line.startswith("-"):
                cur["removed"].append((old, line[1:]))
                old, left_old = old + 1, left_old - 1
            elif not line.startswith("\\"):
                old, new, left_old, left_new = old + 1, new + 1, left_old - 1, left_new - 1
            continue
        m = HUNK.match(line)
        if m and cur is not None:
            old, new = int(m.group(1)), int(m.group(3))
            left_old, left_new = int(m.group(2) or 1), int(m.group(4) or 1)
        elif line.startswith("diff --git "):
            m = re.match(r'diff --git "?a/(.*?)"? "?b/(.*?)"?$', line)
            name = m.group(2) if m else line.split(" b/")[-1]
            cur = out.setdefault(name, {"status": "modified", "added": [], "removed": []})
        elif cur is not None and line.startswith("new file"):
            cur["status"] = "added"
        elif cur is not None and line.startswith("deleted file"):
            cur["status"] = "deleted"
        elif cur is not None and line.startswith("rename from "):
            cur["status"], cur["from"] = "renamed", line[12:]
    return out


def diff(path: str, base: str = "HEAD", target: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Changes from ``base`` to ``target`` (default: the working tree), relative to ``path``."""
    for ref in (base, target):
        if ref is not None and (ref.startswith("-") or not re.fullmatch(r"[\w./@{}~^-]+", ref)):
            raise ValueError("not a Git revision: %r" % ref)
    r = git(path, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--unified=0", "--relative", "-M", base,
            *([target] if target else []), "--", ".")
    if r.returncode != 0:
        raise ValueError(r.stderr.strip()[-200:])
    return parse_diff(r.stdout)


def analyse(repo: Repo, changes: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """What a change means: symbols touched, names removed that are still used, who depends on it, what to test."""
    symbols, dangling, files = [], [], [f for f in changes if f in repo.units]
    for f in files:
        u = repo.units[f]
        touched = {s.qual for l in changes[f]["added"] for s in [u.enclosing(l)] if s}
        symbols += [{"file": f, "symbol": q} for q in sorted(touched)]
    for f, c in changes.items():
        gone: Set[str] = set()
        for _, text in c["removed"]:
            gone |= set(re.findall(r"^\s*(?:export\s+|pub\s+|async\s+)*(?:def|class|function|func|fn|const|interface|type|struct)\s+"
                                   r"(?:\([^)]*\)\s*)?(\w+)", text))
        have = {s.name for s in repo.units[f].symbols} if f in repo.units else set()
        for name in sorted(gone - have):
            uses = [(p, l) for p, l in repo.callers(name) if p != f or c["status"] != "deleted"]
            uses += [(p, i.line) for p, u in repo.units.items() for i in u.imports if any(n == name for n, _ in i.names)]
            if uses and not repo.definitions(name):
                dangling.append({"name": name, "removed_from": f, "still_used_at": ["%s:%d" % x for x in sorted(set(uses))[:8]]})
    imp = repo.impact(files)
    risks = []
    if any(is_test(f) for f in changes):
        risks.append("changes tests: %s" % ", ".join(sorted(f for f in changes if is_test(f))[:5]))
    if any(CONFIG_PATH.search(f) for f in changes):
        risks.append("changes build, test or dependency configuration: %s" % ", ".join(sorted(
            f for f in changes if CONFIG_PATH.search(f))[:5]))
    if dangling:
        risks.append("removes names that are still used: %s" % ", ".join(d["name"] for d in dangling[:5]))
    if files and not imp["tests"] and not all(is_test(f) for f in files):
        risks.append("no test reaches the changed files")
    return {"files": {f: {"status": c["status"], "added": len(c["added"]), "removed": len(c["removed"])} for f, c in sorted(changes.items())},
            "symbols": symbols, "dangling": dangling, "dependents": imp["dependents"][:40], "tests_affected": imp["tests"][:40], "risks": risks}


def recent_lines(path: str, commits: int = 1) -> List[Tuple[str, int]]:
    """Lines changed by the last commits: a mild prior for where a new fault is."""
    try:
        if git(path, "rev-parse", "-q", "--verify", "HEAD~%d" % commits).returncode != 0:
            return []
        return [(f, l) for f, c in diff(path, "HEAD~%d" % commits, "HEAD").items() for l in c["added"]][:5000]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


class Branch:
    """A new branch checked out in a temporary worktree. Removed on exit; the branch stays only if something was
    committed to it."""

    def __init__(self, path: str, name: Optional[str] = None, topic: str = "fix"):
        st = state(path)
        if not st["git"] or not st.get("head"):
            raise ValueError("not a Git repository with at least one commit")
        self.repo, self.head, self.prefix = st["top"], st["head"], st["prefix"]
        slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:40] or "fix"
        self.name = name or "kinora-operator/%s-%s-%s" % (slug, time.strftime("%Y%m%d-%H%M%S"), os.urandom(3).hex())
        if git(self.repo, "check-ref-format", "--branch", self.name).returncode != 0 or self.name.startswith("-"):
            raise ValueError("invalid branch name %r" % self.name)
        if git(self.repo, "rev-parse", "-q", "--verify", "refs/heads/" + self.name).returncode == 0:
            raise ValueError("branch %s already exists" % self.name)
        self.commit_id: Optional[str] = None

    def __enter__(self) -> "Branch":
        self.tmp = tempfile.mkdtemp(prefix="kinora-wt-")
        self.top = os.path.join(self.tmp, os.path.basename(self.repo) or "project")
        r = git(self.repo, "worktree", "add", "-q", "-b", self.name, self.top, self.head, timeout=180)
        if r.returncode != 0:
            shutil.rmtree(self.tmp, ignore_errors=True)
            raise ValueError("git worktree failed: %s" % r.stderr.strip()[-300:])
        self.path = os.path.join(self.top, self.prefix) if self.prefix else self.top
        return self

    def commit(self, files: Iterable[str], message: str) -> str:
        files = list(files)
        r = git(self.path, "add", "--", *files)
        if r.returncode != 0:
            raise ValueError("could not stage the edits: %s" % r.stderr.strip()[-200:])
        staged = git(self.path, "diff", "--cached", "--name-only", "--relative", "-z").stdout.strip("\0").split("\0")
        if set(staged) != set(files):
            raise ValueError("staged files differ from the validated edits: %s" % ", ".join(sorted(set(staged) ^ set(files))[:5]))
        r = git(self.path, "-c", "user.name=Kinora Operator", "-c", "user.email=operator@kinora.local", "commit", "-q", "-m", message)
        if r.returncode != 0:
            raise ValueError("commit failed: %s" % r.stderr.strip()[-200:])
        self.commit_id = git(self.path, "rev-parse", "HEAD").stdout.strip()
        return self.commit_id

    def __exit__(self, *a) -> None:
        git(self.repo, "worktree", "remove", "--force", self.top, timeout=120)
        shutil.rmtree(self.tmp, ignore_errors=True)
        git(self.repo, "worktree", "prune")
        if self.commit_id is None:                         # our own empty branch, still at the starting commit
            git(self.repo, "update-ref", "-d", "refs/heads/" + self.name, self.head)
