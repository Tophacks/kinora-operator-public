"""The software engineering agent: objective in, verified outcome out.

    understand    parse the repository, its architecture, dependencies and Git state (static, nothing runs)
    reproduce     run its checks and tests in a throwaway copy
    localise      rank suspicious lines across files
    repair        search for edits, each validated by the project's own unchanged tests
    test          generate regression, unit and integration tests for the repair
    verify        replay everything on a fresh copy
    deliver       commit to a new branch in a separate worktree, or apply with a backup, or hand over the patch
    report        what was verified, what was not, and what remains

The agent never reports success from a search result alone, never edits acceptance tests, and never touches the
owner's checkout unless ``apply`` was requested, and then only files the owner has not modified."""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import time
from typing import Any, Callable, Dict, List, Optional

from ..mind import code as mcode
from ..mind.redact import scrub_text
from . import deps as depcheck
from . import gitflow, testgen
from .advisor import Advisor
from .js_adapter import ts_units
from .model import Repo, is_test
from .oracle import commands_in
from .repair import Repairer

STOP = set("""the and for fix fixes repair repo repository project code bug issue error test tests failing fails make please
 that this with when should not does from into there problem broken work works working find run all pass find solve""".split())
READ_ONLY = re.compile(r"(?i)^\s*(?:please\s+)?(explain|describe|inspect|map|understand|summari[sz]e|review|analy[sz]e|diagnose|investigate|find out|"
                       r"what|why|how|where|which)\b")
DELIVER = ("branch", "apply", "patch")


def understand(path: str) -> Repo:
    """A repository model, with compiler-made syntax trees for JavaScript/TypeScript where available."""
    repo = Repo(path)
    js = [p for p, u in repo.units.items() if u.language in ("javascript", "typescript")]
    repo.units.update(ts_units(repo.root, js[:2000]))
    return repo


def objective(text: str) -> Dict[str, Any]:
    """What the owner asked for. Words steer localisation; they never relax verification."""
    t = text or ""
    words = [w for w in re.findall(r"[A-Za-z_][\w]{2,}", t) if w.lower() not in STOP]
    fix = re.search(r"(?i)\b(fix|repair|solve|correct|resolve|make .{0,40}pass)\b", t)
    return {"text": t, "mode": "inspect" if READ_ONLY.search(t) and not fix else "repair", "words": words[:40],
            "limits": constraints(t)}


PATH = r"[`'\"]?((?:[\w.*-]+/)*[\w*-]+(?:\.[\w*]+)+|(?:[\w.*-]+/)+[\w.*-]*)[`'\"]?"


def constraints(text: str) -> Dict[str, List[str]]:
    """Files the owner excluded ("do not touch api.py") or limited the work to ("only change src/"). They only narrow."""
    out: Dict[str, List[str]] = {"never": [], "only": []}
    listed = PATH + r"(?:(?:\s*,\s*|\s+(?:and|or|nor)\s+)" + PATH + ")*"
    for key, lead in (("never", r"(?:do not|don't|never|without)\s+(?:touch|chang|modif|edit|alter)\w*\s+(?:the\s+|anything in\s+)?(?:files?\s+)?"),
                      ("only", r"only\s+(?:touch|chang|modif|edit)\w*\s+(?:the\s+)?(?:files?\s+)?|(?:chang|modif|edit)\w*\s+only\s+(?:the\s+)?(?:files?\s+)?")):
        for m in re.finditer(r"(?i)\b(?:%s)(%s)" % (lead, listed), text or ""):
            out[key] += [p.strip(".,;") for p in re.findall(PATH, m.group(1))]
    return out


def permits(limits: Dict[str, List[str]]) -> Callable[[str], bool]:
    def hit(rel: str, pats: List[str]) -> bool:
        return any(fnmatch.fnmatch(rel, p) or rel.startswith(p.rstrip("/*") + "/") or ("/" not in p and fnmatch.fnmatch(rel.rsplit("/", 1)[-1], p)) for p in pats)
    return lambda rel: not hit(rel, limits["never"]) and (not limits["only"] or hit(rel, limits["only"]))


class SoftwareEngineer:
    def __init__(self, emit: Callable[[str], None] = lambda m: None, should_stop: Callable[[], bool] = lambda: False,
                 proposer=None, backup_dir: Optional[str] = None, model: Optional[Callable[..., str]] = None):
        """``proposer(repo, run)`` may contribute candidate ``Edit``s from any source (a model, a rule base, a
        person). They get no privileges: they pass the same protection rules and the same verification.
        ``model`` (``advisor.local(port)`` or ``advisor.provider(p)``) is asked when rules and search have no sure answer."""
        self.model = model
        self.emit, self.should_stop, self.proposer, self.backup_dir = emit, should_stop, proposer, backup_dir

    # ---- read-only
    def inspect(self, path: str, goal: str = "") -> Dict[str, Any]:
        repo = understand(path)
        obj = objective(goal)
        out = {"objective": obj, "path": repo.root, "architecture": repo.architecture(), "dependencies": depcheck.diagnose(repo),
               "git": gitflow.state(repo.root), "relevant": [{"file": p, "score": s} for s, p in repo.search(obj["words"])[:10]]}
        st = out["git"]
        if st.get("git") and st.get("head") and st.get("uncommitted"):
            try:
                out["uncommitted_change"] = gitflow.analyse(repo, gitflow.diff(repo.root, "HEAD"))
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
        return out

    # ---- the whole job
    def engineer(self, path: str, goal: str = "", deliver: str = "branch", budget_s: float = 300, max_candidates: int = 600,
                 generate_tests: bool = True, branch: Optional[str] = None) -> Dict[str, Any]:
        if deliver not in DELIVER:
            raise ValueError("deliver must be one of %s" % ", ".join(DELIVER))
        t0 = time.monotonic()
        path = os.path.realpath(os.path.expanduser(path))
        if not os.path.isdir(path):
            return {"ok": False, "outcome": "refused", "error": "no such folder: %s" % path}
        self.emit("Understanding %s" % path)
        rep = self.inspect(path, goal)
        rep.update(ok=False, delivery={"mode": deliver}, backup=None)
        if rep["objective"]["mode"] == "inspect":
            rep.update(ok=True, outcome="inspected", elapsed_s=round(time.monotonic() - t0, 2))
            return rep
        st = rep["git"]
        dirty = st.get("uncommitted") or []
        if deliver == "branch" and not (st.get("git") and st.get("head")):
            deliver = rep["delivery"]["mode"] = "patch"
            rep["delivery"]["note"] = "not a Git repository with a commit; the verified patch is in the report and nothing was written"
        if deliver == "branch":
            # developed from the committed state, in a worktree of its own
            try:
                with gitflow.Branch(path, branch, topic=goal or "fix") as br:
                    self._work(rep, br.path, path, goal, budget_s, max_candidates, generate_tests, gitflow.recent_lines(path))
                    if dirty:
                        rep["delivery"]["uncommitted"] = "%d uncommitted file(s) in your checkout were left alone and are not part of this work" % len(dirty)
                        if rep["outcome"] == "already passing":
                            rep["note"] = "the committed code passes its tests; a failure you see now comes from the uncommitted changes in %s" % ", ".join(dirty[:5])
                    if rep["ok"] and rep.get("edits"):
                        self._commit(rep, br, goal)
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                rep.update(ok=False, outcome="refused", error=str(e)[:300])
        else:
            self._work(rep, path, path, goal, budget_s, max_candidates, generate_tests, gitflow.recent_lines(path) if st.get("git") else [])
            if deliver == "apply" and rep["ok"] and rep.get("edits"):
                self._apply(rep, path, dirty)
        rep["elapsed_s"] = round(time.monotonic() - t0, 2)
        return rep

    def _work(self, rep, src: str, installed: str, goal: str, budget_s, max_candidates, generate_tests, changed) -> None:
        r = Repairer(src, budget_s=budget_s, max_candidates=max_candidates, words=rep["objective"]["words"], changed=changed,
                     should_stop=self.should_stop, emit=self.emit, proposer=self.proposer, deps=installed,
                     allow=permits(rep["objective"]["limits"]), commands=commands_in(goal), advisor=Advisor(self.model, goal) if self.model else None)
        res = r.repair()
        for k, v in res.items():
            if k not in ("path", "applied"):
                rep[k] = v
        if res["outcome"] != "repaired":
            errs = [d for d in rep["dependencies"] if d["severity"] == "error"]
            if not res["ok"] and errs:
                rep["likely_environment"] = errs[:6]
            return
        repo = Repo(src)
        files = {e["file"]: e["new"] for e in res["edits"]}
        rep["impact"] = repo.impact(files)
        rep["generated_tests"] = {"files": {}, "counts": {}}
        if generate_tests:
            self.emit("Generating regression, unit and integration tests")
            tests = [f.test_file for f in r.base.failures if f.test_file]
            tests += [t for f in r.base.failures for t in [f.id.split("::")[0]] if is_test(t)]
            try:
                gen = testgen.generate(src, files, tests, deps=installed)
            except (OSError, ValueError, SyntaxError) as e:
                gen = {"files": {}, "counts": {}, "notes": ["test generation failed: %s" % e]}
            if gen["files"]:
                v = r.verify(files, gen["files"], times=1)       # the full suite with the new tests in it
                if v["ok"]:
                    gen["suite_with_generated_tests"] = {k: v[k] for k in ("tests", "passed")}
                else:
                    gen = {"files": {}, "counts": {}, "notes": ["generated tests were discarded: the full suite did not pass with them"]}
            rep["generated_tests"] = gen

    def _edits(self, rep) -> Dict[str, Any]:
        out = {e["file"]: (e["original"], e["new"]) for e in rep["edits"]}
        out.update({f: (None, t) for f, t in rep["generated_tests"]["files"].items()})
        return out

    def _commit(self, rep, br: gitflow.Branch, goal: str) -> None:
        edits = self._edits(rep)
        mcode.write_edits(br.path, edits)
        title = "Repair: %s" % (" ".join(scrub_text(goal).split())[:60] or ", ".join(sorted(e["file"] for e in rep["edits"]))[:60])
        v = rep["verification"]
        body = ["", "Edits:"] + ["- %s: %s" % (s["file"], s["edit"]) for s in rep["steps"]] + [
            "", "Verified by Kinora Operator on a fresh copy: %d of %d tests pass, no previously passing test fails," % (v["passed"], v["tests"]),
            "acceptance tests unchanged. Confidence: %s." % rep["confidence"], "Review before merging."]
        commit = br.commit(sorted(edits), "\n".join([title] + body))
        rep["delivery"].update(branch=br.name, commit=commit, base=br.head, pushed=False,
                               note="Your checkout was not touched. The branch is local; nothing was pushed or merged.")

    def _apply(self, rep, path: str, dirty: List[str]) -> None:
        clash = sorted(set(dirty) & {e["file"] for e in rep["edits"]})
        if clash:
            rep["delivery"].update(applied=False, note="verified, but not applied: %s has uncommitted changes" % ", ".join(clash))
            rep.update(ok=False, outcome="refused", error=rep["delivery"]["note"])
            return
        try:
            rep["backup"] = mcode.apply_edits(path, self._edits(rep), self.backup_dir)
            rep["delivery"].update(applied=True, backup=rep["backup"], note="Originals are backed up; undo with mind.code.restore(backup).")
        except (mcode.ApplyRefused, OSError) as e:
            rep["delivery"].update(applied=False, note=str(e))
            rep.update(ok=False, outcome="refused", error="verified, but not applied: %s" % e)


# ---- the report ---------------------------------------------------------------------------------------------------------
def markdown(rep: Dict[str, Any]) -> str:
    a = rep.get("architecture", {})
    L = ["# Engineering report", "", "**Outcome: %s.** %s" % (rep.get("outcome"), rep.get("error") or rep.get("note") or ""), "",
         "Objective: %s" % (rep.get("objective", {}).get("text") or "(none given: make the project's tests pass)"), "", "## Repository", "",
         "- Languages: %s" % ", ".join("%s (%d files)" % x for x in a.get("languages", {}).items()),
         "- Entry points: %s" % (", ".join(a.get("entry_points", [])[:8]) or "none found"),
         "- Most used modules: %s" % (", ".join("%s (%d importers)" % (m["file"], m["imported_by"]) for m in a.get("core_modules", [])[:6]) or "none")]
    for name, c in list(a.get("components", {}).items())[:20]:
        L.append("- `%s`: %d files, %d symbols%s" % (name, c["files"], c["symbols"], ", uses " + ", ".join(list(c["uses"])[:6]) if c["uses"] else ""))
    for c in a.get("cycles", [])[:5]:
        L.append("- Import cycle: %s" % " -> ".join(c[:6]))
    if rep.get("dependencies"):
        L += ["", "## Dependencies and compatibility", ""] + ["- %s, %s (%s): %s. Remedy: %s." % (
            d["severity"], d["package"], d["kind"], d["detail"], d["remedy"]) for d in rep["dependencies"][:15]]
    b = rep.get("baseline")
    if b:
        L += ["", "## Before", "", "%d tests, %d passing, %d failures (%s)" % (b["tests"], b["passed"], len(b["failing"]), ", ".join(b["frameworks"]))]
        L += ["- %s: %s %s" % (f["id"], f["type"], " ".join((f["message"] or "").split())[:160]) for f in b["failing"][:12]]
        L += ["- Environment: %s" % e for e in b["environment"][:5]]
    loc = rep.get("localisation") or {}
    if loc.get("top"):
        L += ["", "## Where", "", "Method: %s" % loc["method"]] + ["- `%s:%d` in %s (%.2f)" % (
            x["file"], x["line"], x["in"] or "module level", x["score"]) for x in loc["top"][:5]]
    if rep.get("steps"):
        L += ["", "## Edits" if rep.get("ok") else "## Partial edits (not applied)", ""] + ["- %s (%s, %s)" % (
            s["edit"], ", ".join(s["files"]), s["result"]) + (". Cause: %s" % s["cause"] if s.get("cause") else "") for s in rep["steps"]]
    for e in rep.get("edits", []):
        L += ["", "```diff", e["diff"].rstrip("\n"), "```"]
    v = rep.get("verification")
    if v:
        L += ["", "## Verification", "", "- Fresh copy, %d run(s): %s, %d of %d tests pass" % (v["runs"], "passed" if v["ok"] else "FAILED", v["passed"], v["tests"]),
              "- Acceptance tests unchanged: %s (%d protected files hashed)" % ("yes" if v["acceptance_tests_unchanged"] else "NO", v["protected_files_hashed"]),
              "- Confidence: %s" % rep.get("confidence", "none")] + ["- Also satisfies the tests: %s" % x for x in rep.get("alternatives", [])[:5]]
    g = rep.get("generated_tests")
    if g:
        L += ["", "## Generated tests", ""] + ["- `%s`" % f for f in g["files"]] + ["- %d %s" % (n, k) for k, n in g["counts"].items()] + [
            "- %s" % n for n in g.get("notes", []) + ([g["note"]] if g.get("note") else [])]
    if rep.get("outcome") == "unrepaired":
        L += ["", "## Not solved", "", "- Trials: %s (%s)" % (rep.get("candidates_tried", 0), ", ".join("%s %d" % x for x in (rep.get("outcomes") or {}).items()))]
        L += ["- Still failing: %s" % f["id"] for f in ((rep.get("partial") or {}).get("remaining") or [])[:8]]
        L += ["- Rejected because it broke %s: %s" % (", ".join(n["breaks"]), n["edit"]) for n in rep.get("near_misses", [])]
        L += ["- Possible environment cause: %s" % d["detail"] for d in rep.get("likely_environment", [])]
    d = rep.get("delivery") or {}
    if d.get("note") or d.get("branch"):
        L += ["", "## Delivery", ""] + (["- Branch `%s`, commit `%s`" % (d["branch"], d["commit"][:12])] if d.get("branch") else []) + [
            "- %s" % x for x in (d.get("note"), d.get("uncommitted")) if x]
    return scrub_text("\n".join(L)) + "\n"
