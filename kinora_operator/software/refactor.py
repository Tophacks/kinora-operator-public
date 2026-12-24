"""Behaviour-preserving changes, verified: rename a function, method, class or constant in the whole project.

A rename is only made where the name has one meaning. Strings and comments are not changed, places that mention the name
there are listed instead. Every check and test that passed before has to pass afterwards, on a fresh copy, with
unchanged tests. If a test uses the old name, it is part of the public interface: Python projects keep an alias."""
from __future__ import annotations

import keyword
import os
import re
from typing import Any, Dict, Optional

from ..mind import code as mcode
from .model import Repo, is_test, protected
from .python_adapter import rename_everywhere
from .repair import Repairer


def rename(path: str, old: str, new: str, apply: bool = False, backup_dir: Optional[str] = None, budget_s: float = 300) -> Dict[str, Any]:
    path = os.path.realpath(os.path.expanduser(path))
    rep: Dict[str, Any] = {"path": path, "ok": False, "outcome": "refused", "edits": [], "applied": False}
    if not (re.fullmatch(r"[A-Za-z_]\w*", old or "") and re.fullmatch(r"[A-Za-z_]\w*", new or "")) or old == new or keyword.iskeyword(new):
        return dict(rep, error="give two different, valid names")
    repo = Repo(path)
    defs = repo.definitions(old)
    if len(defs) != 1:
        return dict(rep, error="%s has %s: %s" % (old, "no definition in this project" if not defs else "several meanings, so a rename could change the wrong one",
                                                 ", ".join("%s:%d" % (p, s.line) for p, s in defs[:6]) or "-"))
    (home, sym), lang = defs[0], repo.units[defs[0][0]].language
    family = {"javascript", "typescript"} if "script" in lang else {lang}
    word = re.compile(r"(?<![\w$])%s(?![\w$])" % re.escape(new))
    taken = [p for p, u in sorted(repo.units.items()) if u.language in family and word.search(repo.text(p))]
    if taken:
        return dict(rep, error="%s is already used in %s" % (new, ", ".join(taken[:6])))
    if lang == "go" and old[0].isupper() != new[0].isupper():
        return dict(rep, error="in Go the first letter decides whether a name is exported; keep its case")
    files = [p for p, u in repo.units.items() if u.language in family and not protected(p)]
    patch = rename_everywhere(repo, old, new, files) if lang == "python" else repo.adapter(home).rename(repo, old, new, files)
    mention = re.compile(r"(?<!\w)%s(?!\w)" % re.escape(old))
    users = [p for p in sorted(repo.units) if repo.units[p].language in family and protected(p) and mention.search(repo.text(p))]
    if users:
        if lang != "python" or sym.parent is not None:
            return dict(rep, error="%s use%s the old name and will not be edited: %s" % ("tests" if all(map(is_test, users)) else "protected files", "s" if len(users) == 1 and not is_test(users[0]) else "", ", ".join(users[:6])))
        patch[home] = patch[home].rstrip("\n") + "\n\n\n%s = %s  # the former name, still in use\n" % (old, new)
        rep["alias"] = "%s = %s in %s, because %s still use the former name" % (old, new, home, ", ".join(users[:6]))
    r = Repairer(path, budget_s=budget_s)
    with mcode.Sandbox(path) as sb:
        base = Repo(sb.root)
        r.base = r.run(base, sb.root, None, budget_s / 3)
    if r.base.error or not r.base.passed:
        return dict(rep, outcome="blocked", error="nothing verifies the change: %s" % (r.base.error or "no test passes in this project"))
    v = r.verify(patch, times=1)
    known = {f.id for f in r.base.failures}
    v["new_failures"] = [f["id"] for f in v["failing"] if f["id"] not in known]
    ok = not v["lost"] and not v["new_failures"] and v["acceptance_tests_unchanged"] and not (v["error"] and not known)
    rep.update(verification=v, outcome="renamed" if ok else "refused", ok=ok,
               edits=[{"file": p, "original": repo.text(p), "new": t, "diff": mcode._diff(repo.text(p), t, p)} for p, t in sorted(patch.items())],
               mentions=["%s:%d" % (f, i) for f in repo.files if os.path.getsize(os.path.join(path, f)) < 500_000
                         for i, l in enumerate((patch.get(f) or repo.text_or_empty(f)).split("\n"), 1) if mention.search(l) and "the former name" not in l][:40])
    if not ok:
        rep["error"] = "the project behaves differently after the rename: %s" % ", ".join((v["lost"] + v["new_failures"])[:6] or [str(v["error"])])
    elif apply:
        try:
            rep["backup"] = mcode.apply_edits(path, {e["file"]: (e["original"], e["new"]) for e in rep["edits"]}, backup_dir)
            rep["applied"] = True
        except (mcode.ApplyRefused, OSError) as e:
            rep.update(ok=False, outcome="refused", error=str(e))
    return rep
