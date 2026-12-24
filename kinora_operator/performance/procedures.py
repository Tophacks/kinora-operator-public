"""Verified edits, stored so that they can be reused on a different project.

``EngineeringMemory`` replays a verified model edit literally: the same text is searched and the same text written.
That fails on the next project, where the misspelt name or the port is another one (docs/ENGINEERING_SUITE_RESULTS.md,
"Retrieval memory and repeat tasks"). A template stores instead *which* setting was corrected and *where the correct
value came from*:

    existing_path   the wrong value named a file that does not exist; the right one names a file that does
    value_from      the right value stands in another project file, on a line that starts with a given key

To reuse a template in a new project, the setting must exist once under the same key, its value must again be wrong in
the same sense, and the source must yield exactly one candidate. Otherwise nothing is proposed.

A template is only learned from an edit that made progress in an objective that was finally *verified*. A grounded
template is a proposal like any other: it goes through ``LLMPlanner.execute`` (path checks, executor authorization,
backup), and the loop verifies the result on the real system and rolls it back if there is no progress.
Values that look like credentials are never stored.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import sqlite3
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..engineering.execution import redact
from ..engineering.llm_planner import _project_files
from ..engineering.memory import signature, tokens
from ..engineering.privacy import redact_secrets

SCHEMA = """CREATE TABLE IF NOT EXISTS templates (
  id INTEGER PRIMARY KEY, signature TEXT, tokens TEXT, template TEXT, os TEXT, successes INTEGER DEFAULT 0,
  failures INTEGER DEFAULT 0, first_ts REAL, last_ts REAL, UNIQUE(signature, template, os));
CREATE TABLE IF NOT EXISTS origins (template INTEGER, signature TEXT, action TEXT, UNIQUE(template, signature, action));"""

_VALUE = re.compile(r"[^\s'\"=,;\[\]{}()<>]+")
_KEY = re.compile(r"^\s*(?:-\s*)?(?:export\s+)?[\"']?([A-Za-z_][\w.\-]*)[\"']?\s*[:=]")
Read = Callable[[str], Optional[str]]


def _key(line: str) -> Optional[str]:
    m = _KEY.match(line)
    return m.group(1) if m else None


def _clean(*texts: str) -> bool:
    return all(redact(t) == t and not redact_secrets(t)[1] for t in texts)


def _changed_line(before: str, after: str) -> Optional[Tuple[str, str]]:
    a, b = before.splitlines(), after.splitlines()
    if len(a) != len(b):
        return None
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    return diff[0] if len(diff) == 1 else None


def _changed_value(old: str, new: str) -> Optional[Tuple[str, str]]:
    """The one value (a run without quotes, blanks or brackets) in which two versions of a line differ."""
    a, b = _VALUE.findall(old), _VALUE.findall(new)
    if len(a) != len(b) or _VALUE.sub("\0", old) != _VALUE.sub("\0", new):
        return None
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    return diff[0] if len(diff) == 1 else None


def _number_change(old: str, new: str) -> Optional[Tuple[str, str, str, str]]:
    """(prefix, old number, new number, suffix) when only one number inside the value changed."""
    a, b = re.split(r"(\d+)", old), re.split(r"(\d+)", new)
    if len(a) != len(b):
        return None
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    if len(diff) != 1 or diff[0] % 2 == 0:
        return None
    i = diff[0]
    return "".join(a[:i]), a[i], b[i], "".join(a[i + 1:])


def _entries(text: str) -> List[Tuple[str, str, str]]:
    """(section, key, line) of every setting in a configuration-like text; section is the last [header] above it."""
    out, section = [], ""
    for l in text.splitlines():
        m = re.match(r"^\s*\[+([^\[\]]+)\]+\s*$", l)
        if m:
            section = m.group(1).strip()
        elif _key(l):
            out.append((section, _key(l), l))
    return out


def _value_of(key: str, line: str) -> List[Tuple[int, str]]:
    at = line.index(key) + len(key)
    return [(m.start() + at, m.group(0)) for m in _VALUE.finditer(line[at:]) if m.group(0) != ":"]


def _exists(files: List[str], base: str, value: str) -> Optional[str]:
    """The project file ``value`` names, seen from the project root or from the folder of the edited file."""
    v = os.path.normpath(value).replace("\\", "/")
    for cand in (v, os.path.normpath(os.path.join(base, v)).replace("\\", "/")):
        if cand in files or any(f.startswith(cand + "/") for f in files):
            return cand
    return None


def derive(path: str, before: str, after: str, files: List[str], read: Read) -> Optional[Dict[str, Any]]:
    """The template behind an edit, or None when the origin of the new value is unknown or ambiguous."""
    line = _changed_line(before, after)
    value = _changed_value(*line) if line else None
    key = _key(line[0]) if line else None
    if not value or not key or _key(line[1]) != key or not _clean(*line):
        return None
    old, new = value
    base = os.path.dirname(path)
    if "/" in new or "." in new:
        if _exists(files, base, new) and not _exists(files, base, old):
            return {"path": path, "key": key, "from": "existing_path"}
    num = _number_change(old, new)
    want = num[2] if num else new
    if len(want) < 3:
        return None                                              # too common to say where it came from
    sources = []
    for f in files:
        for section, k, l in _entries((read(f) if f != path else None) or ""):
            if [v for _, v in _value_of(k, l)] == [want] and _clean(l):
                sources.append((f, section, k))
    if len(set(sources)) != 1:
        return None
    f, section, k = sources[0]
    return {"path": path, "key": key, "from": "value_from", "file": f, "source_section": section, "source_key": k,
            "number_at": len(re.findall(r"\d+", num[0])) if num else None}


def ground(t: Dict[str, Any], files: List[str], read: Read) -> Optional[Dict[str, Any]]:
    """The template applied to this project as an ordinary edit proposal, or None."""
    text = read(t["path"]) if t["path"] in files else None
    lines = [l for _, k, l in _entries(text or "") if k == t["key"]]
    if len(lines) != 1 or text.count(lines[0]) != 1 or not _clean(lines[0]):
        return None
    line = lines[0]
    values = _value_of(t["key"], line)
    if len(values) != 1:
        return None
    pos, old = values[0]
    if t["from"] == "existing_path":
        base = os.path.dirname(t["path"])
        if _exists(files, base, old):
            return None                                          # the path is fine here: a different problem
        ext = os.path.splitext(old)[1]
        rel = [os.path.relpath(f, base).replace("\\", "/") if base else f for f in files if f != t["path"]]
        pool = [f for f in rel if os.path.splitext(f)[1] == ext] if ext else \
            sorted({d for f in rel for d in [os.path.dirname(f)] if d})
        if ext:
            pool = [f for f in pool if os.path.dirname(f) == os.path.dirname(old)] or pool
        close = difflib.get_close_matches(old, pool, n=2, cutoff=0.6)
        if not close or (len(close) == 2 and difflib.SequenceMatcher(None, old, close[0]).ratio()
                         - difflib.SequenceMatcher(None, old, close[1]).ratio() < 0.1):
            return None
        new = close[0]
    else:
        src = [_value_of(k, l) for sec, k, l in _entries(read(t["file"]) or "")
               if (sec, k) == (t["source_section"], t["source_key"])] if t["file"] in files else []
        if len(src) != 1 or len(src[0]) != 1:
            return None
        new = src[0][0][1]
        if t["number_at"] is not None:
            parts = re.split(r"(\d+)", old)
            i = 2 * t["number_at"] + 1
            if i >= len(parts) or not new.isdigit():
                return None
            new = "".join(parts[:i] + [new] + parts[i + 1:])
    if new == old:
        return None
    return {"type": "edit", "path": t["path"], "find": line, "replace": line[:pos] + new + line[pos + len(old):]}


def _digest(action: str) -> str:
    return hashlib.sha256(action.encode("utf-8")).hexdigest()


class ProcedureStore:
    """Templates in their own SQLite file next to the memory database. One object per agent."""
    MIN_SIMILARITY = 0.5

    def __init__(self, path: str) -> None:
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self._pending: Dict[str, Tuple[str, Dict[str, Any]]] = {}      # action -> (evidence, template)
        self._used: Dict[str, int] = {}                                # action -> template id
        self._progress: List[str] = []

    def close(self) -> None:
        self.db.close()

    # ---- during an objective -------------------------------------------------------------------------------------
    def propose(self, scope: str, evidence: str, os_name: str, read: Read) -> Optional[Dict[str, Any]]:
        rows = self.db.execute("SELECT id,signature,tokens,template,successes,failures FROM templates WHERE os=? AND "
                               "successes>failures", (os_name,)).fetchall()
        if not rows:
            return None
        sig, q = signature(evidence), set(tokens(evidence))
        ranked = []
        for tid, s, toks, tpl, ok, bad in rows:
            t = set(toks.split())
            sim = 1.0 if s == sig else len(q & t) / max(1, len(q | t))
            if sim >= self.MIN_SIMILARITY:
                ranked.append((sim * (ok + 1) / (ok + bad + 2), tid, json.loads(tpl)))
        files = _project_files(scope) if ranked else []
        for score, tid, tpl in sorted(ranked, key=lambda x: (-x[0], x[1])):
            action = ground(tpl, files, read)
            key = json.dumps(action, sort_keys=True)
            if action and key not in self._used:
                self._used[key] = tid
                return {"action": action, "confidence": round(score, 3), "diagnosis": "verified procedure: %s in %s was "
                        "wrong before in the same way" % (tpl["key"], tpl["path"])}
        return None

    def observe_edit(self, scope: str, evidence: str, action: Dict[str, Any], before: str, read: Read) -> None:
        """Called before an edit is written: works out what it would teach."""
        find, repl = action.get("find"), action.get("replace")
        if not isinstance(find, str) or not isinstance(repl, str) or before.count(find) != 1:
            return
        path = str(action.get("path", "")).replace("\\", "/")
        path = path[2:] if path.startswith("./") else path
        tpl = derive(path, before, before.replace(find, repl), _project_files(scope), read)
        if tpl:
            self._pending[json.dumps(action, sort_keys=True)] = (evidence, tpl)

    def result(self, action: Any, progress: bool) -> None:
        key = json.dumps(action, sort_keys=True)
        if progress:
            self._progress.append(key)
        elif key in self._used:
            self._count(self._used[key], False)

    # ---- at its end ------------------------------------------------------------------------------------------------
    def finish(self, verified: bool, os_name: str) -> int:
        """Learn from the finished objective. Returns the number of new or confirmed templates."""
        n = 0
        for key in self._progress if verified else ():
            if key in self._used:
                self._count(self._used[key], True)
                n += 1
            elif key in self._pending:
                ev, tpl = self._pending[key]
                now = time.time()
                self.db.execute("INSERT INTO templates(signature,tokens,template,os,successes,first_ts,last_ts) VALUES "
                                "(?,?,?,?,1,?,?) ON CONFLICT(signature,template,os) DO UPDATE SET successes=successes+1, "
                                "last_ts=excluded.last_ts", (signature(ev), " ".join(tokens(ev)),
                                                             json.dumps(tpl, sort_keys=True), os_name, now, now))
                self.db.commit()
                tid = self.db.execute("SELECT id FROM templates WHERE signature=? AND template=? AND os=?", (
                    signature(ev), json.dumps(tpl, sort_keys=True), os_name)).fetchone()[0]
                self.db.execute("INSERT OR IGNORE INTO origins VALUES (?,?,?)", (tid, signature(ev), _digest(key)))
                self.db.commit()
                n += 1
        self._pending, self._used, self._progress = {}, {}, []
        return n

    def withdraw(self, sig: str, action: str) -> int:
        """Forget what was derived from a learned action (its signature and its stored JSON). For memories that can be
        withdrawn: without this, the template would outlive the action it came from. Returns the templates removed."""
        ids = [r[0] for r in self.db.execute("SELECT template FROM origins WHERE signature=? AND action=?", (sig, _digest(action)))]
        for tid in ids:
            self.db.execute("DELETE FROM templates WHERE id=?", (tid,))
            self.db.execute("DELETE FROM origins WHERE template=?", (tid,))
        self.db.commit()
        return len(ids)

    def _count(self, tid: int, ok: bool) -> None:
        self.db.execute("UPDATE templates SET successes=successes+?, failures=failures+?, last_ts=? WHERE id=?",
                        (int(ok), int(not ok), time.time(), tid))
        self.db.commit()

    def stats(self) -> Dict[str, int]:
        n, ok, bad = self.db.execute("SELECT count(*), coalesce(sum(successes),0), coalesce(sum(failures),0) FROM templates").fetchone()
        return {"templates": n, "successes": ok, "failures": bad}
