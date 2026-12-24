"""JavaScript and TypeScript.

Units come from the TypeScript compiler's own syntax tree when a trusted compiler is installed on the machine
(never the copy inside the inspected repository), otherwise from the structural tokenizer. Tests: the Node test
runner, Jest, Vitest, Mocha, and any ``npm test`` script (suite-level only). Coverage: V8, per test."""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote

from .. import confined
from .adapters import Adapter, Edit, Failure, Run, execute, register, tool
from .clike import CLike
from .lex import Tok, match_brackets, tokens
from .model import Import, Symbol, Unit, is_test, protected
from .python_adapter import near

REPORTER = r'''
import { writeFileSync } from "node:fs";
export default async function* report(source) {
  const rows = [], path = [];
  for await (const e of source) {
    const d = e.data ?? {};
    if (e.type === "test:start") { path.length = d.nesting; path.push(d.name); }
    if (e.type === "test:pass" || e.type === "test:fail") {
      const err = d.details?.error, c = err?.cause ?? err;
      const text = (v) => { try { return v === undefined ? undefined : (typeof v === "string" ? v : JSON.stringify(v)); } catch { return String(v); } };
      const named = path.slice(0, d.nesting).concat([d.name]);
      rows.push({ name: named.join(" > "), leaf: d.name, ok: e.type === "test:pass", skip: d.skip !== undefined || d.todo !== undefined,
        file: d.file, line: d.line, suite: d.details?.type === "suite", nesting: d.nesting,
        kind: err?.failureType, type: c?.name, code: c?.code, msg: typeof c === "string" ? c : c?.message, stack: c?.stack,
        expected: text(c?.expected), actual: text(c?.actual) });
    }
    if (e.type === "test:stderr" || e.type === "test:stdout") yield d.message;
  }
  writeFileSync(process.env.KINORA_REPORT, JSON.stringify(rows));
}
'''

#: Runs under Node with a TypeScript compiler that belongs to the machine, on file texts only.
TS_AST = r'''
const fs = require("fs"), path = require("path"), ts = require(process.argv[2]);
const root = process.argv[3], files = JSON.parse(fs.readFileSync(0, "utf8")), out = {};
for (const rel of files) {
  const text = fs.readFileSync(path.join(root, rel), "utf8");
  const sf = ts.createSourceFile(rel, text, ts.ScriptTarget.Latest, true);
  const line = (p) => sf.getLineAndCharacterOfPosition(p).line + 1;
  const u = { symbols: [], imports: [], calls: [], error: null };
  const d = (sf.parseDiagnostics || [])[0];
  if (d) u.error = { msg: ts.flattenDiagnosticMessageText(d.messageText, " "), line: line(d.start) };
  const sym = (n, name, kind, parent, params) => u.symbols.push({ name, kind, line: line(n.getStart(sf)), end: line(n.end),
    parent: parent || null, params: (params || []).map((p) => p.name.getText(sf)),
    exported: !!(n.modifiers || []).some((m) => m.kind === ts.SyntaxKind.ExportKeyword) });
  const visit = (n, parent) => {
    const K = ts.SyntaxKind;
    let next = parent;
    if (ts.isFunctionDeclaration(n) && n.name) { sym(n, n.name.text, "function", parent, n.parameters); next = n.name.text; }
    else if (ts.isClassDeclaration(n) && n.name) { sym(n, n.name.text, "class", null); next = n.name.text; }
    else if (ts.isInterfaceDeclaration(n)) { sym(n, n.name.text, "interface", null); next = n.name.text; }
    else if (ts.isTypeAliasDeclaration(n) || ts.isEnumDeclaration(n)) sym(n, n.name.text, "type", null);
    else if ((ts.isMethodDeclaration(n) || ts.isGetAccessor(n)) && n.name) sym(n, n.name.getText(sf), "method", parent, n.parameters);
    else if (ts.isVariableStatement(n)) for (const v of n.declarationList.declarations) if (ts.isIdentifier(v.name)) {
      const f = v.initializer && (ts.isArrowFunction(v.initializer) || ts.isFunctionExpression(v.initializer));
      if (f || n.parent === sf) sym(n, v.name.text, f ? "function" : "constant", n.parent === sf ? null : parent, f ? v.initializer.parameters : []);
      if (f) next = v.name.text; }
    if (ts.isImportDeclaration(n) || (ts.isExportDeclaration(n) && n.moduleSpecifier)) {
      const names = [], c = n.importClause; let local = null;
      if (c && c.name) local = c.name.text;
      const nb = c ? c.namedBindings : n.exportClause;
      if (nb && nb.elements) for (const e of nb.elements) names.push([(e.propertyName || e.name).text, e.name.text]);
      else if (nb && nb.name) local = nb.name.text;
      u.imports.push({ module: n.moduleSpecifier.text, names, line: line(n.getStart(sf)), local });
    }
    if (ts.isCallExpression(n)) {
      const e = n.expression, name = ts.isIdentifier(e) ? e.text : ts.isPropertyAccessExpression(e) ? e.name.text : null;
      if (name === "require" || e.kind === K.ImportKeyword) { const a = n.arguments[0];
        if (a && ts.isStringLiteral(a)) { const names = [], p = n.parent; let local = null;
          if (p && ts.isVariableDeclaration(p)) { if (ts.isIdentifier(p.name)) local = p.name.text;
            else if (p.name.elements) for (const x of p.name.elements) if (x.name) names.push([(x.propertyName || x.name).getText(sf), x.name.getText(sf)]); }
          u.imports.push({ module: a.text, names, line: line(n.getStart(sf)), local }); } }
      else if (name) u.calls.push([name, line(ts.isPropertyAccessExpression(e) ? e.name.getStart(sf) : e.getStart(sf))]);
    }
    ts.forEachChild(n, (c) => visit(c, next));
  };
  visit(sf, null);
  out[rel] = u;
}
process.stdout.write(JSON.stringify(out));
'''
DIAG = re.compile(r"^(?P<file>[^\s(][^(\n]*)\((?P<line>\d+),(?P<col>\d+)\): error (?P<code>TS\d+): (?P<msg>.+)$", re.M)
FRAME = re.compile(r"(?:\(|at |\s)(?:file://)?((?:/|[A-Za-z]:[\\/])[^\s()]+?):(\d+):(\d+)\)?")
BUILTIN = {"fs", "path", "http", "https", "os", "url", "util", "events", "stream", "crypto", "child_process", "net", "dns",
           "zlib", "assert", "buffer", "querystring", "readline", "tty", "worker_threads", "timers", "process", "module",
           "vm", "cluster", "perf_hooks", "string_decoder", "test", "v8", "async_hooks", "dgram", "tls", "punycode"}
EXT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
PROPS = ["length", "push", "pop", "shift", "unshift", "map", "filter", "reduce", "forEach", "find", "findIndex", "includes",
         "indexOf", "join", "split", "slice", "splice", "sort", "reverse", "concat", "some", "every", "keys", "values",
         "entries", "trim", "replace", "replaceAll", "toUpperCase", "toLowerCase", "startsWith", "endsWith", "padStart",
         "padEnd", "charAt", "charCodeAt", "toString", "toFixed", "has", "get", "set", "add", "delete", "size", "then",
         "catch", "flat", "flatMap", "repeat", "substring", "match", "test", "exec", "fill", "at"]


def trusted_typescript() -> Optional[str]:
    """The TypeScript library installed on the machine (beside ``tsc``), not one inside a repository."""
    t = tool("tsc")
    if not t:
        return None
    lib = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(t))), "lib", "typescript.js")
    return lib if os.path.exists(lib) else None


def ts_units(root: str, files: List[str]) -> Dict[str, Unit]:
    """Syntax-tree units for JavaScript/TypeScript files. Parses text only; nothing in the project runs."""
    lib, node = trusted_typescript(), tool("node")
    if not lib or not node or not files:
        return {}
    import subprocess
    tmp = tempfile.mkdtemp(prefix="kinora-tsast-")
    try:
        script = os.path.join(tmp, "ast.cjs")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(TS_AST)
        p = subprocess.run([node, script, lib, root], input=json.dumps(files), capture_output=True, text=True, timeout=120,
                           cwd=tmp, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(p.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = {}
    for rel, d in data.items():
        u = Unit(rel, ADAPTER.name if not rel.endswith((".ts", ".tsx", ".mts", ".cts")) else TS_ADAPTER.name, "ast")
        u.symbols = [Symbol(s["name"], s["kind"], s["line"], s["end"], s["parent"], s["params"], s["exported"]) for s in d["symbols"]]
        u.imports = [Import(i["module"], [tuple(n) for n in i["names"]], i["line"], 0, i["local"]) for i in d["imports"]]
        u.calls = [tuple(c) for c in d["calls"]]
        u.error = d["error"]
        out[rel] = u
    return out


class JavaScriptAdapter(CLike):
    name = "javascript"
    lang = "javascript"
    exts = (".js", ".mjs", ".cjs", ".jsx")
    entry_rx = re.compile(r"\.listen\(|process\.argv|require\.main\s*===\s*module|^#!.*node", re.M)

    # ---- understanding
    def unit_details(self, u: Unit, text: str, toks: List[Tok], pairs: Dict[int, int]) -> None:
        spans = [(0, len(toks), None)]                       # (first token, last token, class name)
        for k, t in enumerate(toks):
            prev = toks[k - 1].text if k else ""
            nxt = toks[k + 1] if k + 1 < len(toks) else None
            owner = next((s for s in reversed(spans) if s[0] <= k <= s[1]), spans[0])[2]
            if t.text in ("class", "interface", "enum") and nxt is not None and nxt.kind == "id" and prev != ".":
                body, end = self.body_end(toks, pairs, k + 1)
                if body is not None:
                    u.symbols.append(Symbol(nxt.text, "class" if t.text == "class" else "interface", t.line, end, None, [],
                                            prev in ("export", "default", "abstract")))
                    spans.append((body, pairs[body], nxt.text))
            elif t.text == "type" and nxt is not None and nxt.kind == "id" and k + 2 < len(toks) and toks[k + 2].text in ("=", "<"):
                u.symbols.append(Symbol(nxt.text, "type", t.line, t.line, None, [], prev == "export"))
            elif t.text == "function" and nxt is not None:
                j = k + 1 + (nxt.text == "*")
                if toks[j].kind == "id":
                    p = j + 1
                    while p < len(toks) and toks[p].text != "(":
                        p += 1
                    _, end = self.body_end(toks, pairs, pairs.get(p, p) + 1)
                    u.symbols.append(Symbol(toks[j].text, "function", t.line, end, None, self.params(toks, p, pairs.get(p, p)),
                                            prev in ("export", "default") or (prev == "async" and k > 1 and
                                                                              toks[k - 2].text in ("export", "default"))))
            elif t.text in ("const", "let", "var") and nxt is not None and nxt.kind == "id":
                j = k + 2
                while j < len(toks) and toks[j].text not in ("=", ";", ",") and toks[j].line <= t.line + 3:
                    j = pairs.get(j, j) + 1
                v = j + 1
                if j < len(toks) and toks[j].text == "=" and v < len(toks):
                    v += toks[v].text == "async"
                    arrow = v < len(toks) and (toks[v].text == "function" or (v in pairs and self._arrow(toks, pairs[v] + 1)) or
                                               (v + 1 < len(toks) and toks[v].kind == "id" and toks[v + 1].text == "=>"))
                    e, depth_end = j + 1, toks[j].line
                    while e < len(toks) and toks[e].text not in (";",) and not (
                            toks[e].line > depth_end and toks[e].text in ("const", "let", "var", "function", "class", "export",
                                                                         "module", "import", "return", "if", "for")):
                        e = pairs.get(e, e)
                        depth_end = toks[e].line
                        e += 1
                    inner = any(a < k < b for a, b in pairs.items() if toks[a].text == "{")
                    if arrow or not inner:
                        ps = self.params(toks, v, pairs[v]) if arrow and v in pairs else [toks[v].text] if arrow and \
                            toks[v].text != "function" else []
                        u.symbols.append(Symbol(nxt.text, "function" if arrow else "constant", t.line, depth_end, None, ps,
                                                prev == "export"))
            elif owner and t.kind == "id" and nxt is not None and nxt.text in ("(", "<") and prev in (
                    "{", "}", ";", "async", "static", "get", "set", "public", "private", "protected", "*") and t.text not in (
                    "if", "for", "while", "switch", "catch", "return"):
                p = k + 1
                while p < len(toks) and toks[p].text != "(":
                    p += 1
                body, end = self.body_end(toks, pairs, pairs.get(p, p) + 1)
                if body is not None:
                    u.symbols.append(Symbol(t.text, "method", t.line, end, owner, self.params(toks, p, pairs.get(p, p))))
        for m in re.finditer(r"(?m)^[ \t]*(?:import|export)\b((?:[^;'\"`()]|\{[^}]*\})*?)\bfrom\s*(['\"])([^'\"]+)\2|"
                             r"(?m:^[ \t]*)import\s*(['\"])([^'\"]+)\4", text):
            clause, mod = m.group(1) or "", m.group(3) or m.group(5)
            braces = re.search(r"\{([^}]*)\}", clause)
            names = []
            for part in (braces.group(1).split(",") if braces else []):
                p = re.sub(r"^\s*type\s+", "", part).split(" as ")
                if p[0].strip():
                    names.append((p[0].strip(), p[-1].strip()))
            d = re.match(r"\s*(?:type\s+)?(?:\*\s+as\s+)?([\w$]+)", re.sub(r"\{[^}]*\}", "", clause))
            line = text.count("\n", 0, m.start() + len(m.group(0)) - len(m.group(0).lstrip())) + 1
            u.imports.append(Import(mod, names, line, 0, d.group(1) if d else None))
        for m in re.finditer(r"(?:(?:const|let|var)\s+(\{[^}]*\}|[\w$]+)\s*=\s*)?\b(?:require|import)\(\s*(['\"])([^'\"]+)\2\s*\)", text):
            lhs, names = m.group(1) or "", []
            if lhs.startswith("{"):
                names = [(p.split(":")[0].strip(), p.split(":")[-1].strip()) for p in lhs[1:-1].split(",") if p.strip()]
            u.imports.append(Import(m.group(3), names, text.count("\n", 0, m.start()) + 1, 0,
                                    None if lhs.startswith("{") else lhs or None))

    @staticmethod
    def _arrow(toks: List[Tok], k: int) -> bool:
        while k < len(toks) and toks[k].text not in ("=>", ";", "{", "=", "function", "const", "let"):
            k += 1
        return k < len(toks) and toks[k].text == "=>"

    def resolve(self, repo, rel: str, imp) -> List[str]:
        spec = imp.module
        if not spec.startswith("."):
            return self._alias(repo, spec)
        return self._path(repo, os.path.normpath(os.path.join(os.path.dirname(rel), spec)).replace(os.sep, "/"))

    @staticmethod
    def _path(repo, base: str) -> List[str]:
        stem = re.sub(r"\.(js|mjs|cjs|jsx)$", "", base)
        for c in [base] + [stem + e for e in EXT] + [base + e for e in EXT] + [base + "/index" + e for e in EXT]:
            if c in repo.units:
                return [c]
        return []

    def _alias(self, repo, spec: str) -> List[str]:
        """tsconfig ``paths`` and workspace package names."""
        if not hasattr(repo, "_js_alias"):
            table = []
            for f in repo.files:
                b = os.path.basename(f)
                if b not in ("tsconfig.json", "package.json"):
                    continue
                try:
                    d = json.loads(re.sub(r",(\s*[}\]])", r"\1", re.sub(r"(?m)^\s*//.*$", "", repo.text(f))))
                except (ValueError, OSError):
                    continue
                here = os.path.dirname(f)
                if b == "package.json" and here and isinstance(d, dict) and d.get("name"):
                    table.append((d["name"], here, os.path.join(here, str(d.get("main") or "index.js"))))
                o = (d.get("compilerOptions") or {}) if b == "tsconfig.json" and isinstance(d, dict) else {}
                for k, vs in (o.get("paths") or {}).items():
                    for v in vs[:1]:
                        table.append((k.rstrip("*"), os.path.normpath(os.path.join(here, o.get("baseUrl", "."), v.rstrip("*"))), None))
            repo._js_alias = table
        for prefix, target, main in repo._js_alias:
            if main and spec == prefix:
                return self._path(repo, os.path.normpath(main).replace(os.sep, "/")) or self._path(repo, target + "/src/index")
            if spec.startswith(prefix) and prefix and (prefix.endswith("/") or main is None or spec[len(prefix):][:1] == "/"):
                return self._path(repo, os.path.normpath(os.path.join(target, spec[len(prefix):].lstrip("/"))).replace(os.sep, "/"))
        return []

    def external(self, repo, rel: str, imp) -> Optional[str]:
        s = imp.module
        if s.startswith((".", "/", "#")) or s.startswith("node:") or s.split("/")[0] in BUILTIN or self._alias(repo, s):
            return None
        return "/".join(s.split("/")[:2]) if s.startswith("@") else s.split("/")[0]

    # ---- testing
    def _package(self, repo) -> Dict[str, Any]:
        try:
            d = json.loads(repo.text("package.json"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _tests(self, repo) -> List[str]:
        return [f for f in repo.files if f.endswith(EXT) and re.search(
            r"\.(test|spec)\.\w+$|(^|/)(test|tests|__tests__)/[^/]+$|(^|/)test[-_.][^/]*$|(^|/)test\.\w+$", f)
            and "fixture" not in f and "helper" not in f]

    def _script(self, repo) -> str:
        s = str((self._package(repo).get("scripts") or {}).get("test") or "")
        return "" if "no test specified" in s else s

    def has_tests(self, repo) -> bool:
        return bool(tool("node")) and bool(self._script(repo) or self._tests(repo))

    def _runner(self, repo) -> str:
        s = self._script(repo)
        for name in ("jest", "vitest", "mocha"):
            if re.search(r"(^|[\s/])%s\b" % name, s):
                return name
        if re.search(r"\bnode\b.*--test\b", s) and "&&" not in s:
            return "node"
        if not s or not s.strip():
            return "node"
        return "npm"

    def _bin(self, root: str, name: str) -> Optional[str]:
        p = os.path.join(root, "node_modules", ".bin", name + (".cmd" if os.name == "nt" else ""))
        return p if os.path.exists(p) else None

    def _node_args(self, repo, root: str) -> Tuple[List[str], List[str]]:
        """(options, test files) of the project's own ``node --test`` command."""
        opts, files = [], []
        try:
            words = shlex.split(self._script(repo))
        except ValueError:
            words = []
        words = words[words.index("node") + 1:] if "node" in words else []
        skip = False
        for w in words:
            if skip:
                skip = False
            elif w.startswith("--test-reporter") or w in ("--test", "--watch"):
                skip = w in ("--test-reporter", "--test-reporter-destination")
            elif w in ("--import", "--require", "-r", "--loader", "--experimental-loader"):
                opts.append(w)
                files.append(None)                         # its value follows; moved below
            elif w.startswith("-"):
                opts.append(w)
            elif files and files[-1] is None:
                files.pop()
                opts.append(w)
            else:
                g = [os.path.relpath(x, root).replace(os.sep, "/") for x in sorted(glob.glob(os.path.join(root, w), recursive=True))]
                for x in g:
                    files += [t for t in self._tests(repo) if t.startswith(x.rstrip("/") + "/")] if os.path.isdir(
                        os.path.join(root, x)) else [x]
        return opts, [f for f in files if f] or self._tests(repo)

    def run(self, repo, root: str, only=None, timeout: float = 300, each: float = 0) -> Run:
        kind = self._runner(repo)
        tmp = confined.mkdtemp("kinora-node-")
        try:
            if kind == "node":
                return self._node(repo, root, only, timeout, tmp, each)
            if kind in ("jest", "vitest", "mocha"):
                exe = self._bin(root, kind)
                if not exe:
                    return Run(error="%s is not installed in the project (npm install)" % kind, frameworks=[kind])
                return self._framework(repo, root, kind, exe, only, timeout, tmp)
            return self._npm(repo, root, timeout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _node(self, repo, root, only, timeout, tmp, each=0, cover: Optional[str] = None, pattern: Optional[str] = None) -> Run:
        rep, out = os.path.join(tmp, "reporter.mjs"), os.path.join(tmp, "report.json")
        with open(rep, "w", encoding="utf-8") as fh:
            fh.write(REPORTER)
        opts, files = self._node_args(repo, root)
        if only:
            files = [f for f in files if any(o.split("::")[0] == f for o in only)] or files
        if not files:
            return Run(error="no test files found", frameworks=["node --test"])
        env = {"KINORA_REPORT": out, "NODE_NO_WARNINGS": "1"}
        if cover:
            env["NODE_V8_COVERAGE"] = cover
        argv = [tool("node"), "--test", "--test-reporter", "file://" + rep if os.name != "nt" else "file:///" + rep.replace("\\", "/"),
                "--test-timeout", str(int(1000 * (each or min(30, timeout))))] + opts
        if pattern:
            argv += ["--test-name-pattern", pattern]
        r = execute(argv + files, root, timeout, env)
        try:
            with confined.open_result(out) as fh:
                rows = json.load(fh)
        except (OSError, ValueError):
            return Run(error="tests timed out" if r.get("timeout") else "node --test failed: %s" % (r["err"] or r["out"])[-500:],
                       duration_s=r["duration_s"], tail=(r["out"] + r["err"])[-3000:], frameworks=["node --test"])
        run = Run(duration_s=r["duration_s"], tail=(r["out"] + r["err"])[-3000:], frameworks=["node --test"])
        real = os.path.realpath(root)
        bad_files = set()
        for x in rows:
            f = os.path.relpath(os.path.realpath(x["file"]), real).replace(os.sep, "/") if x.get("file") else "?"
            whole = x["nesting"] == 0 and os.path.realpath(os.path.join(real, x["leaf"])) == os.path.join(real, f) and x["leaf"].endswith(EXT)
            if x["suite"] or x.get("kind") == "subtestsFailed":
                continue
            if whole and (x["ok"] or any(t.startswith(f + "::") for t in run.tests)):
                continue
            tid = "%s::%s" % (f, "(load)" if whole else x["name"])
            run.tests[tid] = "skip" if x["skip"] and x["ok"] else "pass" if x["ok"] else "fail"
            if not x["ok"]:
                fl = self._failure(repo, root, tid, x.get("type") or "Error", x.get("msg") or "", x.get("stack") or "",
                                   x.get("expected"), x.get("actual"), f)
                if whole:                                  # the file did not load: the reason is on stderr
                    bad_files.add(f)
                    one = r if len(files) == 1 else execute([tool("node")] + opts + [f], root, min(30, timeout), {"NODE_NO_WARNINGS": "1"})
                    self._from_stderr(repo, root, fl, one["out"] + one["err"])
                if x.get("line") and not fl.frames:
                    fl.frames = [{"file": f, "line": x["line"], "func": "test"}]
                run.failures.append(fl)
        return run

    def _frames(self, repo, root: str, stack: str) -> List[Dict[str, Any]]:
        real, out = os.path.realpath(root), []
        for m in FRAME.finditer(stack):
            p = os.path.realpath(unquote(m.group(1)))
            if p.startswith(real + os.sep) and os.sep + "node_modules" + os.sep not in p[len(real):]:
                out.append({"file": os.path.relpath(p, real).replace(os.sep, "/"), "line": int(m.group(2)), "col": int(m.group(3)), "func": ""})
        return out[::-1]

    def _failure(self, repo, root, tid, typ, msg, stack, expected=None, actual=None, test_file="") -> Failure:
        msg = re.sub(r"\x1b\[[\d;]*m", "", msg)
        f = Failure(tid, "test", self.name, typ, msg[:3000], frames=self._frames(repo, root, re.sub(r"\x1b\[[\d;]*m", "", stack)),
                    expected=expected, actual=actual, test_file=test_file)
        return f

    def _from_stderr(self, repo, root, f: Failure, text: str) -> None:
        text = re.sub(r"\x1b\[[\d;]*m", "", text)
        m = re.search(r"(?m)^(?:Uncaught )?(\w*Error)(?: \[(\w+)\])?: (.+)$", text)
        if m:
            f.type, f.msg = m.group(1), m.group(3)
        head = re.search(r"(?m)^(?:file://)?((?:/|[A-Za-z]:[\\/])[^\s:]+):(\d+)$", text)      # the location Node prints first
        frames = self._frames(repo, root, text)
        if head:
            frames += self._frames(repo, root, " %s:%s:1" % (head.group(1), head.group(2)))
        f.frames = frames or f.frames

    def _framework(self, repo, root, kind, exe, only, timeout, tmp) -> Run:
        out = os.path.join(tmp, "report.json")
        files = sorted({o.split("::")[0] for o in only}) if only else []
        argv = {"jest": [exe, "--json", "--outputFile=" + out, "--ci"] + files,
                "vitest": [exe, "run", "--reporter=json", "--outputFile=" + out] + files,
                "mocha": [exe, "--reporter", "json", "--reporter-option", "output=" + out] + files}[kind]
        r = execute(argv, root, timeout)
        run = Run(duration_s=r["duration_s"], tail=(r["out"] + r["err"])[-3000:], frameworks=[kind])
        try:
            with confined.open_result(out) as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            if r["rc"] == 0:
                run.error = "%s produced no report" % kind
                return run
            f = Failure("(load)", "test", self.name, "Error", (r["err"] or r["out"])[-1500:])
            self._from_stderr(repo, root, f, r["err"] + r["out"])
            if r.get("timeout"):
                run.error = "tests timed out"
            run.tests["(load)"] = "fail"
            run.failures.append(f)
            return run
        real = os.path.realpath(root)
        if kind == "mocha":
            for t in d.get("tests", []):
                rel = os.path.relpath(os.path.realpath(t.get("file") or real), real).replace(os.sep, "/")
                tid, err = "%s::%s" % (rel, t["fullTitle"]), t.get("err") or {}
                run.tests[tid] = "fail" if err else "pass" if "duration" in t else "skip"
                if err:
                    run.failures.append(self._failure(repo, root, tid, err.get("name") or "AssertionError", err.get("message", ""),
                                                      err.get("stack", ""), err.get("expected"), err.get("actual"), rel))
            return run
        for s in d.get("testResults", []):
            rel = os.path.relpath(os.path.realpath(s.get("name", real)), real).replace(os.sep, "/")
            for t in s.get("assertionResults", []):
                tid = "%s::%s" % (rel, t.get("fullName") or t.get("title"))
                st = t.get("status")
                run.tests[tid] = {"passed": "pass", "failed": "fail"}.get(st, "skip")
                if st == "failed":
                    msg = re.sub(r"\x1b\[[\d;]*m", "", "\n".join(t.get("failureMessages") or []))
                    m = re.match(r"(\w*Error): ([^\n]*)", msg)
                    e, a = re.search(r"(?m)^Expected: (.+)$", msg), re.search(r"(?m)^Received: +(.+)$", msg)
                    run.failures.append(self._failure(repo, root, tid, m.group(1) if m else "AssertionError", msg[:1500], msg,
                                                      e and e.group(1), a and a.group(1), rel))
            if s.get("status") == "failed" and not s.get("assertionResults"):
                f = self._failure(repo, root, rel + "::(load)", "Error", s.get("message", ""), s.get("message", ""), None, None, rel)
                self._from_stderr(repo, root, f, s.get("message", ""))
                run.tests[f.id] = "fail"
                run.failures.append(f)
        return run

    def _npm(self, repo, root, timeout) -> Run:
        npm = tool("npm")
        if not npm:
            return Run(error="npm is not installed", frameworks=["npm test"])
        r = execute([npm, "test", "--silent"], root, timeout)
        text = r["out"] + "\n" + r["err"]
        run = Run(duration_s=r["duration_s"], tail=text[-3000:], frameworks=["npm test"])
        for m in re.finditer(r"(?m)^(not ok|ok) (\d+) (?:- )?(.+)$", text):         # TAP (tape, tap, node:test)
            tid = "tap::%s" % m.group(3)
            if run.tests.get(tid) != "fail":
                run.tests[tid] = "pass" if m.group(1) == "ok" else "fail"
            if m.group(1) == "not ok":
                block = text[m.end():]
                block = block[:block.find("\n  ...")] if "\n  ..." in block else block[:1500]
                e, a = re.search(r"(?m)^\s*expected: (.+)$", block), re.search(r"(?m)^\s*actual:\s+(.+)$", block)
                run.failures.append(self._failure(repo, root, tid, "AssertionError", m.group(3), block, e and e.group(1),
                                                  a and a.group(1)))
        if r.get("timeout"):
            run.error = "tests timed out"
        elif not run.tests or (r["rc"] != 0 and not run.failures):
            run.tests["npm test"] = "pass" if r["rc"] == 0 else "fail"
            if r["rc"] != 0:
                if re.search(r"(sh|cmd)[^\n]*: (\S+: )?(not found|command not found)|is not recognized", text):
                    run.environment.append("the test script needs a tool that is not installed: %s" % text.strip()[-200:])
                f = Failure("npm test", "test", self.name, "Error", text[-1200:])
                self._from_stderr(repo, root, f, text)
                run.failures.append(f)
        return run

    def checks(self, repo, root: str, timeout: float = 300) -> Run:
        run = Run()
        if "tsconfig.json" not in repo.files or self.name != "typescript":
            for p, u in sorted(repo.units.items()):
                if u.language == self.name and u.error and not is_test(p):
                    run.failures.append(Failure("build:%s" % p, "build", self.name, "SyntaxError", u.error["msg"], p, u.error["line"]))
            return run
        tsc = self._bin(root, "tsc") or tool("tsc")
        if not tsc:
            return run
        r = execute([tsc, "--noEmit", "--pretty", "false", "-p", "."], root, timeout)
        run.duration_s, run.frameworks, run.tail = r["duration_s"], ["tsc"], r["out"][-1500:]
        for m in DIAG.finditer(r["out"]):
            f, msg = m.group("file").strip().replace("\\", "/"), m.group("msg")
            env = is_test(f) or re.search(r"Cannot find type definition file|@types/|Cannot find module '(?![./])|"
                                          r"is deprecated and will stop|Cannot find name '(process|Buffer|require|module|__dirname|"
                                          r"console|setTimeout|describe|it|test|expect)'", msg)
            if env or f.startswith("node_modules"):
                run.environment.append("%s:%s %s" % (f, m.group("line"), msg[:160]))
                continue
            if f in repo.units:
                run.failures.append(Failure("build:%s:%s:%s" % (f, m.group("code"), re.sub(r"\d+", "N", msg)[:120]), "build", self.name,
                                            m.group("code"), msg, f, int(m.group("line")), int(m.group("col"))))
            else:
                run.environment.append("%s %s" % (m.group("code"), msg[:160]))
        for line in re.findall(r"(?m)^error TS\d+: .+$", r["out"]):
            run.environment.append(line[:200])
        return run

    def coverage(self, repo, root: str, run: Run, timeout: float = 120):
        if self._runner(repo) != "node":
            return {}
        bad = [t for t in run.tests if run.tests[t] == "fail" and "::" in t and not t.endswith("::(load)")][:8]
        near_bad = {t.split("::")[0] for t in bad}
        good = sorted((t for t in run.tests if run.tests[t] == "pass" and "::" in t), key=lambda t: (t.split("::")[0] not in near_bad, t))[:24]

        def one(t):
            f, name = t.split("::", 1)
            tmp = confined.mkdtemp("kinora-v8-")
            try:
                # the hierarchy joined by spaces is what --test-name-pattern matches
                pat = "^%s$" % re.escape(name.replace(" > ", " "))
                self._node(repo, root, [t], min(60, timeout), tmp, cover=os.path.join(tmp, "cov"), pattern=pat)
                return t, self._v8(repo, root, os.path.join(tmp, "cov"))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        with ThreadPoolExecutor(max_workers=2) as ex:
            return {t: c for t, c in ex.map(one, bad + good) if c}

    def _v8(self, repo, root: str, folder: str):
        real, lines = os.path.realpath(root), set()
        for p in glob.glob(os.path.join(folder, "*.json")):
            try:
                with confined.open_result(p) as fh:
                    scripts = json.load(fh)["result"]
            except (OSError, ValueError, KeyError):
                continue
            for s in scripts:
                path = unquote(re.sub(r"^file://(/(?=[A-Za-z]:))?", "", s["url"]))
                if not os.path.realpath(path).startswith(real + os.sep):
                    continue
                rel = os.path.relpath(os.path.realpath(path), real).replace(os.sep, "/")
                if rel not in repo.units or is_test(rel):
                    continue
                text = repo.text(rel)
                if not text.isascii():
                    text = text.encode("utf-16-le").decode("utf-16-le")
                count = [0] * (len(text) + 1)
                for fn in s["functions"]:
                    top = fn["functionName"] == "" and fn["ranges"][0]["startOffset"] == 0
                    for r in fn["ranges"]:                                  # outer ranges come first
                        for i in range(r["startOffset"], min(r["endOffset"], len(text))):
                            count[i] = 0 if top else r["count"]
                pos = 0
                for n, l in enumerate(text.split("\n"), 1):
                    body = l.strip()
                    if body and body not in ("}", "{", "});", "};") and any(count[pos:pos + len(l)]):
                        lines.add((rel, n))
                    pos += len(l) + 1
        return lines

    # ---- repairing
    def exports(self, repo, rel: str) -> List[str]:
        text, u = repo.text(rel), repo.units[rel]
        out = {s.name for s in u.symbols if s.exported and s.parent is None and s.kind != "method"}
        for m in re.finditer(r"(?:export|module\.exports\s*=)\s*\{([^}]*)\}", text):
            out |= {re.split(r"\s+as\s+|:", p)[-1 if " as " in p else 0].strip() for p in m.group(1).split(",") if p.strip()}
        out |= set(re.findall(r"(?:module\.)?exports\.([\w$]+)\s*=", text))
        return sorted(x for x in out if re.fullmatch(r"[\w$]+", x))

    def _all(self, repo) -> List[str]:
        return [p for p, u in repo.units.items() if u.language in ("javascript", "typescript")]

    def editable(self, repo) -> List[str]:
        return [p for p in self._all(repo) if not protected(p)]

    def evidence(self, repo, failure: Failure) -> List[Edit]:
        msg, out = failure.msg, []
        frames = [f for f in failure.frames if f["file"] in repo.units]
        top = frames[-1] if frames and not protected(frames[-1]["file"]) else None
        file, line, col = (failure.file, failure.line, failure.col) if failure.kind == "build" else \
            (top["file"], top["line"], top.get("col", 0)) if top else ("", 0, 0)
        if file and protected(file):
            file = ""
        if file and repo.units[file].error:
            out += self.bracket_fixes(repo, file, line)
        else:
            for p in self.editable(repo):
                if repo.units[p].error and (failure.type == "SyntaxError"):
                    out += self.bracket_fixes(repo, p, repo.units[p].error["line"])
        m = re.search(r"Did you mean (?:to write |the (?:static|instance) member )?'(?:[\w$]+\.)?([\w$]+)'", msg)
        q = re.search(r"(?:Cannot find name|Property|exported member(?: named)?|no exported member) '([\w$]+)'", msg)
        if m and q and file:
            t = self.replace_at(repo, file, line, q.group(1), m.group(1), col)
            if t:
                out.append(Edit("use %s instead of %s (compiler suggestion)" % (m.group(1), q.group(1)), {file: t}, "evidence", 1.0, (file, line)))
        m = re.search(r"(?:^|\s)([\w$]+) is not defined|Cannot find name '([\w$]+)'", msg)
        if m and file:
            name = m.group(1) or m.group(2)
            out += self.name_edits(repo, failure, name, file, line, self.scope_names(repo, file, line) + [
                s.name for s in repo.units[file].symbols] + [l for i in repo.units[file].imports for _, l in i.names], .93, col)
            for p in self._all(repo):
                if p != file and not is_test(p) and name in self.exports(repo, p):
                    out.append(Edit("import %s from %s" % (name, p), {file: self._add_import(repo, file, p, name)}, "evidence", .95, (file, line)))
        m = re.search(r"does not provide an export named '([\w$]+)'|has no exported member (?:named )?'([\w$]+)'", msg)
        if m:
            out += self._missing_export(repo, failure, m.group(1) or m.group(2), msg, file)
        m = re.search(r"Cannot find module '([^']+)'", msg)
        if m:
            out += self._missing_module(repo, m.group(1), failure, file)
        m = re.search(r"Property '([\w$]+)' does not exist on type|(?:[\w$\])]+\.)?([\w$]+)(?:\(\.\.\.\))? is not a function|"
                      r"reading '([\w$]+)'|is not a constructor", msg)
        if m and any(m.groups()):
            name = next(g for g in m.groups() if g)
            members = self._members(repo)
            if file:
                ls = repo.text(file).split("\n")
                # "reading 'x'" names the property read from undefined: the misspelt one is its owner
                owner = re.search(r"([\w$]+)(?:\([^()]*\)|\[[^\]]*\])?\??\.%s\b" % re.escape(name), ls[line - 1]) if m.group(3) else None
                for bad in ([owner.group(1)] if owner else []) + [name]:
                    out += self.name_edits(repo, failure, bad, file, line, members + PROPS, .9, 0)
            last = failure.frames[-1] if failure.frames else None
            if last and is_test(last["file"]) and not m.group(3):
                for n in near(name, members):
                    out.append(Edit("restore the name %s (now %s)" % (name, n), self.rename(repo, n, name, self.editable(repo)), "evidence", .92))
        m = re.search(r"Expected (\d+)(?:-\d+)? arguments?, but got (\d+)|not assignable to", msg)
        if m and file:
            for e in self.mutants(repo, file, line):
                out.append(Edit(e.desc, e.changes, "evidence", e.weight * .9, e.where))
        if failure.kind == "test" and re.search(r"null|undefined", msg) and top:
            out += self._guard(repo, top)
        out += self.literal_edits(repo, failure)
        return [e for e in out if e.changes and all(not protected(p) and v != repo.text_or_empty(p) for p, v in e.changes.items())]

    def _guard(self, repo, top) -> List[Edit]:
        sym = repo.units[top["file"]].enclosing(top["line"])
        if not sym or not sym.params or sym.end == sym.line:
            return []
        text = repo.text(top["file"])
        toks = tokens(text, self.lang)
        pairs, _ = match_brackets(toks)
        k = next((i for i, t in enumerate(toks) if t.line >= sym.line and t.text == "{" and i in pairs and
                  toks[pairs[i]].line == sym.end), None)
        out = []
        for p in sym.params[:2] if k is not None else []:
            for v, w in (("null", .4), ("undefined", .35), ("0", .35), ("[]", .35), ("''", .3), ("false", .25)):
                a = toks[k].end
                out.append(Edit("return %s when %s is missing" % (v, p), {top["file"]: text[:a] + "\n  if (%s === undefined || %s === null) return %s;" % (
                    p, p, v) + text[a:]}, "evidence", w, (top["file"], sym.line)))
        return out

    def _members(self, repo) -> List[str]:
        """Names the project itself defines as members: methods, object keys, assigned properties, exports."""
        out = set()
        for p in self._all(repo):
            if is_test(p):
                continue
            out |= {s.name for s in repo.units[p].symbols}
            out |= set(re.findall(r"(?:[{,]\s*|^\s*)([A-Za-z_$][\w$]*)\s*\??:(?!:)", repo.text(p), re.M))
            out |= set(re.findall(r"\bthis\.([\w$]+)\s*=[^=]", repo.text(p)))
        return sorted(out)

    def _spec(self, repo, importer: str, target: str) -> str:
        r = os.path.relpath(target, os.path.dirname(importer) or ".").replace(os.sep, "/")
        styles = [i.module for i in repo.units[importer].imports if i.module.startswith(".")]
        if styles and not any(re.search(r"\.\w+$", s) for s in styles):
            r = re.sub(r"\.\w+$", "", r)
        elif target.endswith((".ts", ".tsx")) and any(s.endswith(".js") for s in styles):
            r = re.sub(r"\.tsx?$", ".js", r)
        return r if r.startswith(".") else "./" + r

    def _add_import(self, repo, file: str, target: str, name: str) -> str:
        text, spec = repo.text(file), self._spec(repo, file, target)
        cjs = "require(" in text and not re.search(r"(?m)^\s*import\b", text)
        line = "const { %s } = require('%s');" % (name, spec) if cjs else "import { %s } from '%s';" % (name, spec)
        at = max([i.line for i in repo.units[file].imports], default=0) if text else 0
        ls = text.split("\n")
        if at and not re.search(r"['\"]\)?;?\s*$", ls[at - 1]):
            while at < len(ls) and not re.search(r"['\"]\)?;?\s*$", ls[at - 1]):
                at += 1
        return "\n".join(ls[:at] + [line] + ls[at:])

    def _missing_export(self, repo, failure, name, msg, file) -> List[Edit]:
        m = re.search(r"requested module '([^']+)'|Module '\"([^\"]+)\"'", msg)
        spec = (m.group(1) or m.group(2)) if m else ""
        users = []
        src = None
        for p in self._all(repo):
            for i in repo.units[p].imports:
                if any(n == name for n, _ in i.names) and (not spec or os.path.basename(i.module).split(".")[0] ==
                                                           os.path.basename(spec).split(".")[0]):
                    users.append(p)
                    src = src or next(iter(self.resolve(repo, p, i)), None)
        edit, tests_use, out = [p for p in users if not protected(p)], any(protected(p) for p in users), []
        for p in self.editable(repo):
            if p != src and name in self.exports(repo, p):
                ch = {}
                for u in edit:
                    ch[u] = self._retarget(repo, u, name, p)
                out.append(Edit("import %s from %s in %d file(s)" % (name, p, len(edit)), ch, "evidence", .97))
        if src:
            for n in near(name, self.exports(repo, src)):
                if edit:
                    out.append(Edit("use the current name %s for %s in %d file(s)" % (n, name, len(edit)), self.rename(repo, name, n, edit),
                                    "evidence", .6 if tests_use else .95))
                out.append(Edit("restore the name %s (now %s)" % (name, n), self.rename(repo, n, name, self.editable(repo)), "evidence",
                                .96 if tests_use else .55))
            if not protected(src) and any(s.name == name for s in repo.units[src].symbols):
                text = repo.text(src)
                out.append(Edit("export %s" % name, {src: re.sub(
                    r"(?m)^((?:async\s+)?(?:function|class|const|let|interface|type|enum)\s+%s\b)" % re.escape(name), r"export \1", text, count=1)},
                    "evidence", .97, (src, 1)))
        return out

    def _retarget(self, repo, user, name, target) -> str:
        text = repo.text(user)
        for m in re.finditer(r"(import\s*(?:type\s*)?\{)([^}]*)(\}\s*from\s*['\"][^'\"]+['\"];?)", text):
            parts = [p.strip() for p in m.group(2).split(",") if p.strip()]
            mine = [p for p in parts if p.split(" as ")[0].strip() == name]
            if mine:
                keep = [p for p in parts if p not in mine]
                new = "import { %s } from '%s';" % (mine[0], self._spec(repo, user, target))
                if keep:
                    new = "%s %s %s\n%s" % (m.group(1), ", ".join(keep), m.group(3), new)
                return text[:m.start()] + new + text[m.end():]
        return text

    def _missing_module(self, repo, wanted, failure, file) -> List[Edit]:
        """A relative import that names no file: wrong name, folder or extension."""
        from ..engineering.projskills import closest
        real, out = os.path.realpath(repo.root), []
        base = os.path.basename(wanted)
        for p in self.editable(repo):
            for i in repo.units[p].imports:
                if not i.module.startswith(".") or self.resolve(repo, p, i) and re.search(r"\.\w+$", i.module):
                    if not (i.module.startswith(".") and wanted.endswith(i.module.lstrip("./")) and self.resolve(repo, p, i)):
                        continue
                hit = self.resolve(repo, p, i)
                if not hit:
                    if os.path.basename(i.module) != base and os.path.basename(i.module) != os.path.splitext(base)[0]:
                        continue
                    miss = os.path.normpath(os.path.join(os.path.dirname(p), i.module)).replace(os.sep, "/")
                    pool = [f for f in self._all(repo) if not is_test(f)]
                    same = [f for f in pool if os.path.splitext(os.path.basename(f))[0] == os.path.splitext(os.path.basename(miss))[0]]
                    best = same[0] if len(same) == 1 else closest(miss if os.path.splitext(miss)[1] else miss + os.path.splitext(p)[1], pool, .6)[0]
                    hit = [best] if best else []
                for h in hit[:1]:
                    r = os.path.relpath(h, os.path.dirname(p) or ".").replace(os.sep, "/")
                    new = r if r.startswith(".") else "./" + r
                    if not os.path.splitext(i.module)[1] and "is not supported" not in failure.msg and "require(" in repo.text(p):
                        new = os.path.splitext(new)[0]
                    t = re.sub(r"(['\"])%s\1" % re.escape(i.module), lambda k: k.group(1) + new + k.group(1), repo.text(p))
                    out.append(Edit("import %s instead of %s" % (new, i.module), {p: t}, "evidence", .95, (p, i.line)))
        return out


class TypeScriptAdapter(JavaScriptAdapter):
    name = "typescript"
    lang = "typescript"
    exts = (".ts", ".tsx", ".mts", ".cts")

    def has_tests(self, repo) -> bool:            # one npm project, one suite: whichever language has the tests owns it
        return JavaScriptAdapter.has_tests(self, repo) and any(repo.units[f].language == self.name for f in self._tests(repo) if f in repo.units)


class _PlainJs(JavaScriptAdapter):
    def has_tests(self, repo) -> bool:
        return JavaScriptAdapter.has_tests(self, repo) and not TS_ADAPTER.has_tests(repo)


ADAPTER = register(_PlainJs())
TS_ADAPTER = register(TypeScriptAdapter())
