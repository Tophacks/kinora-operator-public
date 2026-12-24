"""Faults between code and the files it names: a misspelled path, a data file that does not parse.

The same in every language, because they are recognised from the operating system's or the parser's own message."""
from __future__ import annotations

import json
import os
import re
from typing import Any, List, Optional

from .adapters import Edit, Failure
from .model import protected

MISSING = re.compile(r"(?:No such file or directory: |ENOENT: no such file or directory, \w+ |\bopen |cannot find the (?:file|path)[^:]*: )(['\"]?)([^'\"\n:]+)\1")


def same_numbers(a: str, b: str) -> bool:
    """Paths whose numbers differ (2026-q1.csv and 2026-q2.csv, v1/api.json and v2/api.json) name different things, however
    similar they look: reading one for the other would give a wrong result that no error reveals."""
    nums = lambda t: re.findall(r"\d+", t)
    (da, fa), (db, fb) = os.path.split(a), os.path.split(b)
    return nums(fa) == nums(fb) and (nums(da) == nums(db) or not nums(da) or not nums(db))


def near_name(name: str, pool: List[str]) -> List[str]:
    import difflib
    low = {p.lower(): p for p in pool}
    if name.lower() in low and low[name.lower()] != name:
        return [low[name.lower()]]
    stem, ext = os.path.splitext(name)
    hits = [p for p in difflib.get_close_matches(name, pool, 4, .72) if p != name and same_numbers(name, p)]
    return sorted(hits, key=lambda p: (os.path.splitext(p)[1] != ext, -difflib.SequenceMatcher(None, stem, os.path.splitext(p)[0]).ratio()))


def edits(repo: Any, f: Failure) -> List[Edit]:
    return missing_file(repo, f) + broken_data(repo, f)


def missing_file(repo: Any, f: Failure) -> List[Edit]:
    m = MISSING.search(f.msg)
    if not m:
        return []
    raw = m.group(2).strip()
    path = os.path.relpath(raw, repo.root) if os.path.isabs(raw) else os.path.normpath(raw)
    path = path.replace(os.sep, "/")
    if path.startswith(".."):
        return []
    parts, done = path.split("/"), repo.root
    for i, p in enumerate(parts):
        if os.path.exists(os.path.join(done, p)):
            done = os.path.join(done, p)
            continue
        try:
            pool = sorted(x for x in os.listdir(done) if not x.startswith("."))
        except OSError:
            return []
        out: List[Edit] = []
        for n, new in enumerate(near_name(p, pool)[:3]):
            changes, where, spot = {}, ("", 0), {x["file"] for x in f.frames}
            for rel, u in sorted(repo.units.items()):
                if protected(rel) or p not in repo.text_or_empty(rel):
                    continue
                text = repo.text(rel)
                fixed = re.sub(r"(?<![\w.-])%s(?![\w-])" % re.escape(p), lambda _: new, text)
                if fixed != text:
                    changes[rel] = fixed
                    if not where[0] or rel in spot:
                        where = (rel, text[:text.index(p)].count("\n") + 1)
            if changes:
                out.append(Edit("line %d: refer to %s instead of %s" % (where[1], new, p), changes, "evidence", .97 - .12 * n, where,
                                "%s does not exist; the folder contains %s" % (p, new)))
        # the file is somewhere else in the project
        for rel in [x for x in repo.files if x.rsplit("/", 1)[-1] == parts[-1] and x != path and same_numbers(x, path)][:2] if not out else ():
            for q, u in sorted(repo.units.items()):
                text = repo.text_or_empty(q)
                if not protected(q) and raw in text:
                    out.append(Edit("refer to %s instead of %s" % (rel, raw), {q: text.replace(raw, rel)}, "evidence", .9,
                                    (q, text[:text.index(raw)].count("\n") + 1), "%s does not exist; the file is %s" % (raw, rel)))
        return out
    return []


def _json_fixes(text: str) -> List[tuple]:
    # strings are matched first and kept as they are: ",}" inside one is data, not syntax
    outside = lambda rx, new: re.sub(r'("(?:\\.|[^"\\\n])*")|' + rx, lambda m: m.group(1) or new(m), text)
    out = [("remove the trailing comma", outside(r",(\s*[}\]])", lambda m: m.group(2))),
           ("remove comments", outside(r"//[^\n]*|/\*.*?\*/", lambda m: "")),
           ("use double quotes", re.sub(r"'([^'\"\n]*)'", r'"\1"', text)),
           ("remove the byte-order mark", text.lstrip("\ufeff"))]
    both = out[1][1]
    both = re.sub(r'("(?:\\.|[^"\\\n])*")|,(\s*[}\]])', lambda m: m.group(1) or m.group(2), both)
    out.append(("remove comments and trailing commas", both))
    try:
        json.loads(text)
    except ValueError as e:
        at = getattr(e, "pos", 0)
        if "delimiter" in str(e):
            k = len(text[:at].rstrip())
            out.insert(0, ("insert the missing comma", text[:k] + "," + text[k:]))
        stack = []
        for t in re.finditer(r'"(?:\\.|[^"\\])*"|[{}\[\]]', text):
            c = t.group(0)
            if c in "{[":
                stack.append("}" if c == "{" else "]")
            elif c in "}]" and stack:
                stack.pop()
        if stack:
            out.append(("close the brackets", text.rstrip() + "\n" + "".join(reversed(stack)) + "\n"))
    return out


def broken_data(repo: Any, f: Failure) -> List[Edit]:
    if not re.search(r"JSON", f.type + f.msg) and f.type not in ("JSONDecodeError",):
        return []
    out = []
    for rel in repo.files:
        if not rel.endswith(".json") or protected(rel):
            continue
        text = repo.text_or_empty(rel)
        why = _bad_json(text)
        if why:
            for desc, new in _json_fixes(text):
                if new != text and _bad_json(new) is None:
                    out.append(Edit("%s in %s" % (desc, rel), {rel: new}, "evidence", .96, (rel, int(re.search(r"line (\d+)|$", why).group(1) or 1)),
                                    "%s is not valid JSON: %s" % (rel, why)))
                    break
    return out


def _bad_json(text: str) -> Optional[str]:
    try:
        json.loads(text)
        return None
    except ValueError as e:
        return str(e)[:160]
    except RecursionError:
        return None
