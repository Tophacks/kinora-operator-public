"""Generate regression, unit and integration tests for a repaired project (Python, JavaScript, TypeScript).

Inputs are the literal arguments the project already uses plus boundary variations of them. Each is run on the
original and on the repaired code:

    regression    the two disagree: the test fails on the original and passes on the repair
    unit          they agree: the test pins behaviour the repair must not disturb
    integration   the same, for functions in other files that reach the repaired one through the call graph

Expected values are recorded from the repaired code. They pin its behaviour; they are not independent proof that
the behaviour is what the owner wants, and the generated file says so. Generated tests go to a new file and are kept
only if they pass on the repair, repeatedly, and (regression tests) fail on the original.
"""
from __future__ import annotations

import ast
import json
import os
import re
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .. import confined
from ..mind import code as mcode
from .adapters import execute, tool
from .lex import match_brackets, split_args, tokens
from .model import Repo, is_test
from .repair import run_project

MAX_INPUTS = 40
PY_PROBE = r'''
import copy, importlib, json, os, signal, sys
root, spec = os.path.realpath(sys.argv[1]), json.loads(sys.argv[2])
sys.path[:1] = spec["path"]
out = []
class Slow(BaseException):
    pass
def boom(*a):
    raise Slow()
if hasattr(signal, "setitimer"):
    signal.signal(signal.SIGALRM, boom)
sink = open(os.devnull, "w")
for mod, name, args in spec["calls"]:
    rec = {"ok": False}
    try:
        old, sys.stdout = sys.stdout, sink
        if hasattr(signal, "setitimer"):
            signal.setitimer(signal.ITIMER_REAL, 2)
        try:
            v = getattr(importlib.import_module(mod), name)(*eval(args, {"__builtins__": {}}))
        finally:
            sys.stdout = old
            if hasattr(signal, "setitimer"):
                signal.setitimer(signal.ITIMER_REAL, 0)
        r = repr(v)
        import ast
        if len(r) < 400 and ast.literal_eval(r) == v:
            rec = {"ok": True, "value": r, "kind": type(v).__name__}
    except Slow:
        rec = {"ok": False, "slow": True}
    except (SyntaxError, ValueError) as e:
        rec = {"ok": False, "raises": type(e).__name__}
    except Exception as e:
        rec = {"ok": False, "raises": type(e).__name__}
    out.append(rec)
json.dump(out, open(sys.argv[3], "w"))
'''
JS_PROBE = r'''
import { writeFileSync } from "node:fs";
import { isDeepStrictEqual } from "node:util";
const calls = JSON.parse(process.argv[2]), out = [];
console.log = console.info = console.warn = () => {};
for (const [url, name, args] of calls) {
  let rec = { ok: false };
  try {
    const m = await import(url), f = m[name] ?? m.default?.[name];
    const v = await f(...(0, eval)("[" + args + "]"));
    const s = JSON.stringify(v);
    if (s !== undefined && s.length < 400 && isDeepStrictEqual(JSON.parse(s), v)) rec = { ok: true, value: s, kind: typeof v };
  } catch (e) { rec = { ok: false, raises: e?.name ?? "Error" }; }
  out.push(rec);
}
writeFileSync(process.argv[3], JSON.stringify(out));
process.exit(0);
'''


def _vary(v: Any) -> List[Any]:
    """Boundary variations of a literal."""
    if isinstance(v, bool):
        return [not v]
    if isinstance(v, int):
        return [v + 1, v - 1, 0]
    if isinstance(v, float):
        return [v + 1, 0.0, -v]
    if isinstance(v, str):
        return ["", v + v[-1:], v.upper()]
    if isinstance(v, (list, tuple)):
        t = type(v)
        return [t(), v[:1], v[::-1], v + v[:1]]
    return []


def _around(args: Tuple[Any, ...]) -> List[Tuple[Any, ...]]:
    return [args[:i] + (x,) + args[i + 1:] for i, v in enumerate(args) for x in _vary(v)]


# ---- which functions, with which inputs --------------------------------------------------------------------------
def targets(repo: Repo, patch: Dict[str, str], base: Repo) -> List[Tuple[str, str, str]]:
    """(kind, file, function) for the functions a patch touched and those that reach them from other files."""
    out: List[Tuple[str, str, str]] = []
    touched: Set[str] = set()
    for rel in patch:
        if rel not in repo.units:
            continue
        u, old = repo.units[rel], base.text_or_empty(rel).split("\n")
        new = repo.text(rel).split("\n")
        import difflib
        lines = [j + 1 for tag, _, _, a, b in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes() if tag != "equal"
                 for j in range(a, max(b, a + 1))]
        for l in lines:
            s = u.enclosing(l)
            while s is not None:
                touched.add(s.name)
                if s.kind == "function" and s.parent is None and ("unit", rel, s.name) not in out:
                    out.append(("unit", rel, s.name))
                s = next((x for x in u.symbols if x.name == s.parent and x.line <= l <= x.end), None) if s.parent else None
    seen, layer = set(touched), set(touched)
    for _ in range(4):
        nxt = set()
        for p, u in repo.units.items():
            if is_test(p):
                continue
            for n, l in u.calls:
                if n in layer:
                    s = u.enclosing(l)
                    if s and s.name not in seen:
                        seen.add(s.name)
                        nxt.add(s.name)
                        if s.kind == "function" and s.parent is None and p not in patch:
                            out.append(("integration", p, s.name))
        layer = nxt
    return out[:12]


def _py_inputs(repo: Repo, name: str) -> List[Tuple[Any, ...]]:
    found: List[Tuple[Any, ...]] = []
    for p, u in repo.units.items():
        if u.language != "python" or u.error or not any(n == name for n, _ in u.calls):
            continue
        for n in ast.walk(ast.parse(repo.text(p))):
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", None)) == name and not n.keywords:
                try:
                    a = tuple(ast.literal_eval(x) for x in n.args)
                except (ValueError, TypeError):
                    continue
                if a and a not in found:
                    found.append(a)
    more = [b for a in found for b in _around(a)]
    out: List[Tuple[Any, ...]] = []
    for a in found + more:
        if repr(a) not in map(repr, out) and len(repr(a)) < 300:
            out.append(a)
    return out[:MAX_INPUTS]


def _js_inputs(repo: Repo, name: str) -> List[str]:
    found: List[Tuple[Any, ...]] = []
    for p, u in repo.units.items():
        if u.language not in ("javascript", "typescript") or not any(n == name for n, _ in u.calls):
            continue
        text = repo.text(p)
        toks = tokens(text, u.language)
        pairs, _ = match_brackets(toks)
        for k, t in enumerate(toks[:-1]):
            if t.text == name and toks[k + 1].text == "(" and k + 1 in pairs and pairs[k + 1] > k + 2:
                inner = toks[k + 2:pairs[k + 1]]
                if all(x.kind in ("num", "str") and not x.text.startswith("`") or x.text in ("[", "]", "{", "}", ",", ":", "-", "true", "false", "null")
                       or (x.kind == "id" and inner[i + 1:i + 2] and inner[i + 1].text == ":") for i, x in enumerate(inner)):
                    src = re.sub(r"([{,]\s*)([A-Za-z_$][\w$]*)\s*:", r'\1"\2":', text[toks[k + 1].end:toks[pairs[k + 1]].start])
                    src = re.sub(r"'([^'\"\\]*)'", r'"\1"', re.sub(r",\s*$", "", src))
                    try:
                        a = tuple(json.loads("[%s]" % re.sub(r",(\s*[}\]])", r"\1", src)))
                    except ValueError:
                        continue
                    if a not in found:
                        found.append(a)
    out: List[str] = []
    for a in found + [b for a in found for b in _around(a)]:
        s = json.dumps(a, ensure_ascii=False)[1:-1]
        if s not in out and len(s) < 300:
            out.append(s)
    return out[:MAX_INPUTS]


# ---- running them on both versions ----------------------------------------------------------------------------------
def _probe_py(root: str, calls: List[List[str]]) -> List[Dict[str, Any]]:
    path = [root] + ([os.path.join(root, "src")] if os.path.isdir(os.path.join(root, "src")) else [])
    with confined.folder("kinora-probe-") as tmp:
        script, out = os.path.join(tmp, "probe.py"), os.path.join(tmp, "out.json")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(PY_PROBE)
        mcode.run_limited([mcode.python_for(root), script, root, json.dumps({"path": path, "calls": calls}), out], root, 60)
        try:
            with confined.open_result(out) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return []


def _probe_js(root: str, calls: List[List[str]]) -> List[Dict[str, Any]]:
    with confined.folder("kinora-probe-") as tmp:
        script, out = os.path.join(tmp, "probe.mjs"), os.path.join(tmp, "out.json")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(JS_PROBE)
        from pathlib import Path
        execute([tool("node"), script, json.dumps([[Path(root, f).as_uri(), n, a] for f, n, a in calls]), out], root, 60, {"NODE_NO_WARNINGS": "1"})
        try:
            with confined.open_result(out) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return []


def _choose(rows: List[Tuple[str, str, str, str, str, Dict[str, Any], Dict[str, Any]]]) -> List[Tuple[str, ...]]:
    """At most three distinguishing and two agreeing inputs for each function, with distinct results."""
    out, count = [], {}
    for kind, f, name, mod, args, old, new in rows:
        if not new.get("ok"):
            continue
        label = "regression" if old != new else kind
        key = (f, name, label)
        got = count.setdefault(key, set())
        if len(got) >= (3 if label == "regression" else 2) or (label != "regression" and new["value"] in got):
            continue
        got.add(new["value"] if label != "regression" else (args,))
        out.append((label, f, name, mod, args, new["value"], new["kind"]))
    return out


# ---- writing the file -------------------------------------------------------------------------------------------------
NOTE = ("Generated by Kinora Operator after a verified repair. The expected values were recorded from the repaired\n"
        "%scode: they pin its behaviour and are not independent proof that it is the intended one.")


def _slug(s: str) -> str:
    return re.sub(r"\W+", "_", s).strip("_").lower()


def _write_py(repo: Repo, cases: List[Tuple[str, ...]], failing: str) -> Tuple[str, str]:
    mods = sorted({(mod, name) for _, _, name, mod, _, _, _ in cases})
    alias = {(m, n): ("%s_%s" % (_slug(m), n) if sum(x[1] == n for x in mods) > 1 else n) for m, n in mods}
    ls = ['"""%s"""' % (NOTE % ""), "import unittest", ""]
    ls += ["from %s import %s%s" % (m, n, "" if alias[(m, n)] == n else " as " + alias[(m, n)]) for m, n in mods] + ["", ""]
    for label in ("regression", "unit", "integration"):
        mine = [c for c in cases if c[0] == label]
        if not mine:
            continue
        ls.append("class Generated%s(unittest.TestCase):" % label.capitalize())
        for i, (_, _, name, mod, args, value, kind) in enumerate(mine, 1):
            call = "%s(%s)" % (alias[(mod, name)], args[1:-1].rstrip(",") if args.startswith("(") else args)
            chk = "self.assertIs(%s, %s)" % (call, value) if kind in ("bool", "NoneType") else \
                "self.assertAlmostEqual(%s, %s)" % (call, value) if kind == "float" else "self.assertEqual(%s, %s)" % (call, value)
            ls += ["    def test_%s_%d(self):" % (_slug(name), i), "        " + chk, ""]
        ls.append("")
    d = os.path.dirname(failing) if failing else "tests" if any(f.startswith("tests/") for f in repo.files) else ""
    base = (d + "/" if d else "") + "test_kinora_%s" % _slug(cases[0][2])
    n, rel = 1, base + ".py"
    while rel in repo.files:
        n += 1
        rel = "%s_%d.py" % (base, n)
    return rel, "\n".join(ls).rstrip("\n") + "\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n"


def _write_js(repo: Repo, cases: List[Tuple[str, ...]], failing: str, runner: str) -> Tuple[str, str]:
    d = os.path.dirname(failing) or ("test" if any(f.startswith("test/") for f in repo.files) else "")
    ext = os.path.splitext(failing)[1] or ".js"
    mid = ".spec" if ".spec." in failing else ".test"
    base = (d + "/" if d else "") + "kinora-%s" % _slug(cases[0][2]).replace("_", "-")
    n, rel = 1, base + mid + ext
    while rel in repo.files:
        n += 1
        rel = "%s-%d%s%s" % (base, n, mid, ext)
    cjs = "require(" in repo.text_or_empty(failing) and not re.search(r"(?m)^\s*import\b", repo.text_or_empty(failing))
    ls = ["// " + (NOTE % "// ").replace("\n// ", "\n// ")]
    if runner == "node":
        ls += ["const test = require('node:test');", "const assert = require('node:assert/strict');"] if cjs else \
            ["import test from 'node:test';", "import assert from 'node:assert/strict';"]
    elif runner == "vitest":
        ls.append("import { test, expect } from 'vitest';")
    by: Dict[str, Set[str]] = {}
    for c in cases:
        by.setdefault(c[1], set()).add(c[2])
    for f, names in sorted(by.items()):
        spec = os.path.relpath(f, d or ".").replace(os.sep, "/")
        spec = spec if spec.startswith(".") else "./" + spec
        ls.append(("const { %s } = require('%s');" if cjs else "import { %s } from '%s';") % (", ".join(sorted(names)), spec))
    ls.append("")
    for i, (label, _, name, _, args, value, _) in enumerate(cases, 1):
        call = "%s(%s)" % (name, args)
        body = "assert.deepEqual(await %s, %s);" % (call, value) if runner == "node" else "expect(await %s).toEqual(%s);" % (call, value)
        ls.append("test(%s, async () => { %s });" % (json.dumps("%s: %s %d" % (label, name, i)), body))
    return rel, "\n".join(ls) + "\n"


# ---- entry point --------------------------------------------------------------------------------------------------------
def generate(path: str, patch: Dict[str, str], failing_tests: Iterable[str] = (), deps: Optional[str] = None) -> Dict[str, Any]:
    """Generated and validated test files for ``patch``: ``{"files": {rel: text}, "counts": {...}, "validated": bool}``."""
    with mcode.Sandbox(path, deps=deps) as old, mcode.Sandbox(path, deps=deps) as new:
        base = Repo(old.root)
        for rel, text in patch.items():
            new.write(rel, text)
        repo = Repo(new.root)
        todo = targets(repo, patch, base)
        if not todo:
            return {"files": {}, "counts": {}, "note": "the repair is not inside a top-level function that can be called directly"}
        out: Dict[str, Any] = {"files": {}, "counts": {}, "notes": []}
        failing = [f for f in failing_tests if f in repo.files]
        for family, exts in (("python", (".py",)), ("js", (".js", ".mjs", ".cjs", ".ts", ".mts", ".jsx", ".tsx"))):
            mine = [t for t in todo if t[1].endswith(exts)]
            if not mine:
                continue
            rows, meta = [], []
            for kind, f, name in mine:
                if family == "python":
                    mod = repo.adapter(f)._dotted(repo, f, next((t for t in failing if t.endswith(".py")), f))
                    meta += [(kind, f, name, mod, repr(a)) for a in _py_inputs(repo, name)]
                elif name in repo.adapter(f).exports(repo, f):
                    meta += [(kind, f, name, f, a) for a in _js_inputs(repo, name)]
            if not meta:
                out["notes"].append("no literal inputs were found for %s" % ", ".join(sorted({t[2] for t in mine})))
                continue
            calls = [[m[3], m[2], m[4]] for m in meta]
            probe = _probe_py if family == "python" else _probe_js
            a, b, again = probe(old.root, calls), probe(new.root, calls), probe(new.root, calls)
            if len(b) != len(meta) or b != again:
                out["notes"].append("the repaired functions could not be sampled reproducibly")
                continue
            a = a if len(a) == len(b) else [{"ok": False}] * len(b)
            rows = [m + (x, y) for m, x, y in zip(meta, a, b)]
            cases = _choose(rows)
            if not cases:
                out["notes"].append("no sampled input gave a result that can be written as a literal")
                continue
            near = next((t for t in failing if t.endswith(exts)), "")
            if family == "python":
                rel, text = _write_py(repo, cases, near)
            else:
                runner = repo.adapter(mine[0][1])._runner(repo)
                if runner == "npm":
                    out["notes"].append("the npm test script is custom; no test file was generated for it")
                    continue
                rel, text = _write_js(repo, cases, near, runner)
            ok, why = _validate(old, new, rel, text, any(c[0] == "regression" for c in cases))
            if ok:
                out["files"][rel] = text
                for c in cases:
                    out["counts"][c[0]] = out["counts"].get(c[0], 0) + 1
            else:
                out["notes"].append("%s was discarded: %s" % (rel, why))
        out["validated"] = bool(out["files"])
        if out["files"] and not out["counts"].get("regression"):
            out["notes"].append("no sampled input separates the original from the repair; the existing failing test remains the regression test")
        return out


def _validate(old: mcode.Sandbox, new: mcode.Sandbox, rel: str, text: str, regression: bool) -> Tuple[bool, str]:
    for sb in (old, new):
        os.makedirs(os.path.dirname(os.path.join(sb.root, rel)), exist_ok=True)
        sb.write(rel, text)
    try:
        repo = Repo(new.root)
        stem = os.path.splitext(os.path.basename(rel))[0].split(".")[0]
        mine = lambda r: {t: s for t, s in r.tests.items() if stem in t}
        for _ in range(2):
            r = run_project(repo, new.root, None, 120)
            if not mine(r) or any(s != "pass" for s in mine(r).values()):
                return False, "it does not pass on the repaired code" if mine(r) else "the project's runner does not collect it"
        if regression:
            r = run_project(Repo(old.root), old.root, None, 120)
            if mine(r) and all(s == "pass" for s in mine(r).values()):
                return False, "it also passes on the original code"
        return True, ""
    finally:
        for sb in (old, new):
            os.unlink(os.path.join(sb.root, rel))
