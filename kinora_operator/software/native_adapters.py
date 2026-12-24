"""Go and Rust: structural units, compiler-guided repairs, native test runners. Go also has per-test coverage."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from typing import Dict, List, Optional

from .. import confined
from .adapters import Edit, Failure, Run, execute, register, tool
from .clike import CLike
from .lex import Tok
from .model import Import, Symbol, Unit, is_test, protected
from .python_adapter import near

GO_STD = {"fmt", "strings", "strconv", "errors", "math", "sort", "os", "time", "bytes", "bufio", "io", "regexp", "sync",
          "context", "unicode", "slices", "maps", "log", "path", "json", "http", "filepath", "rand", "utf8", "atomic"}
GO_PATH = {"json": "encoding/json", "http": "net/http", "filepath": "path/filepath", "rand": "math/rand",
           "utf8": "unicode/utf8", "atomic": "sync/atomic"}


class GoAdapter(CLike):
    name = "go"
    lang = "go"
    exts = (".go",)
    entry_rx = re.compile(r"(?m)^func main\(\)")

    def unit_details(self, u: Unit, text: str, toks: List[Tok], pairs: Dict[int, int]) -> None:
        for k, t in enumerate(toks):
            if t.text == "func" and k + 1 < len(toks):
                j, owner = k + 1, None
                if toks[j].text == "(":                                  # method receiver
                    ids = [x.text for x in toks[j:pairs.get(j, j)] if x.kind == "id"]
                    owner = ids[-1] if ids else None
                    j = pairs.get(j, j) + 1
                if j >= len(toks) or toks[j].kind != "id":
                    continue
                p = j + 1
                while p < len(toks) and toks[p].text != "(":
                    p += 1
                _, end = self.body_end(toks, pairs, pairs.get(p, p) + 1)
                u.symbols.append(Symbol(toks[j].text, "method" if owner else "function", t.line, end, owner,
                                        self.params(toks, p, pairs.get(p, p)), toks[j].text[0].isupper()))
            elif t.text == "type" and k + 1 < len(toks) and toks[k + 1].kind == "id":
                _, end = self.body_end(toks, pairs, k + 1)
                u.symbols.append(Symbol(toks[k + 1].text, "type", t.line, max(end, t.line), None, [], toks[k + 1].text[0].isupper()))
            elif t.text in ("const", "var") and k + 1 < len(toks) and toks[k + 1].kind == "id" and not any(
                    a < k < b for a, b in pairs.items() if toks[a].text == "{"):
                u.symbols.append(Symbol(toks[k + 1].text, "constant", t.line, t.line, None, [], toks[k + 1].text[0].isupper()))
            elif t.text == "import" and k + 1 < len(toks):
                rng = range(k + 1, pairs[k + 1]) if toks[k + 1].text == "(" and k + 1 in pairs else range(k + 1, min(k + 3, len(toks)))
                for i in rng:
                    if toks[i].kind == "str":
                        mod = toks[i].text.strip('"`')
                        alias = toks[i - 1].text if toks[i - 1].kind == "id" and toks[i - 1].text != "import" else None
                        u.imports.append(Import(mod, [], toks[i].line, 0, alias or mod.split("/")[-1]))

    def _module(self, repo) -> str:
        m = re.search(r"(?m)^module\s+(\S+)", repo.text_or_empty("go.mod"))
        return m.group(1) if m else ""

    def resolve(self, repo, rel: str, imp) -> List[str]:
        mod = self._module(repo)
        if not mod or not (imp.module == mod or imp.module.startswith(mod + "/")):
            return []
        d = imp.module[len(mod):].strip("/")
        return [p for p in repo.units if p.endswith(".go") and os.path.dirname(p) == d and not p.endswith("_test.go")]

    def external(self, repo, rel: str, imp) -> Optional[str]:
        first = imp.module.split("/")[0]
        return None if "." not in first or self.resolve(repo, rel, imp) or imp.module.startswith(self._module(repo) or "\0") else imp.module

    def has_tests(self, repo) -> bool:
        return bool(tool("go")) and "go.mod" in repo.files and any(f.endswith("_test.go") for f in repo.files)

    @staticmethod
    def _env(root: str) -> Dict[str, str]:
        mod = os.path.join(os.path.expanduser("~"), "go", "pkg", "mod")
        return {"GOCACHE": confined.go_cache(root, tool("go")), "GOMODCACHE": os.environ.get("GOMODCACHE", mod), "GOFLAGS": ""}

    def run(self, repo, root: str, only=None, timeout: float = 300, each: float = 0) -> Run:
        argv = [tool("go"), "test", "-json", "-vet=off", "-timeout", "%ds" % int(each * 4 if each else min(timeout, 240))]
        if only:
            names = sorted({o.split("::")[-1].split("/")[0] for o in only if "::" in o})
            pkgs = sorted({"./" + o.split("::")[0] for o in only if "::" in o})
            argv += ["-run", "^(%s)$" % "|".join(names)] + pkgs if names else ["./..."]
        else:
            argv += ["./..."]
        r = execute(argv, root, timeout, self._env(root))
        run = Run(duration_s=r["duration_s"], tail=(r["out"] + r["err"])[-3000:], frameworks=["go test"])
        mod, text, other = self._module(repo), {}, []
        for line in r["out"].splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                other.append(line)
                continue
            pkg = e.get("Package", "")
            pkg = pkg[len(mod):].strip("/") if pkg.startswith(mod) else pkg
            key = (pkg or ".") + "::" + e.get("Test", "")
            if e.get("Action") in ("output", "build-output"):
                (other if "Test" not in e else text.setdefault(key, [])).append(e.get("Output", "").rstrip("\n"))
            elif e.get("Test") and e.get("Action") in ("pass", "fail", "skip"):
                run.tests[key] = e["Action"]
        whole = "\n".join(other) + "\n" + r["err"]
        self._diagnostics(repo, whole, run)
        parents = {t.rsplit("/", 1)[0] for t in run.tests if "/" in t.split("::")[1]}
        for t in sorted(run.tests):
            if run.tests[t] == "fail" and t not in parents:
                run.failures.append(self._failure(repo, root, t, "\n".join(text.get(t, []))))
        for key, ls in text.items():                       # a crash ends the test without a result event
            if key not in run.tests and any("panic:" in x for x in ls):
                run.tests[key] = "fail"
                run.failures.append(self._failure(repo, root, key, "\n".join(ls)))
        if r.get("timeout"):
            run.error = "tests timed out"
        elif r["rc"] != 0 and not run.failures:
            if run.environment:
                run.error = run.environment[0]
            elif "panic: test timed out" in whole + r["out"]:
                run.tests["(timeout)"] = "fail"
                run.failures.append(Failure("(timeout)", "test", self.name, "Timeout", "test timed out"))
            else:
                run.error = "go test failed: %s" % whole.strip()[-500:]
        return run

    def _diagnostics(self, repo, text: str, run: Run) -> None:
        for m in re.finditer(r"(?m)^(?:vet: )?(\.?/?[\w./-]+\.go):(\d+):(\d+): (.+)$", text):
            f = os.path.normpath(m.group(1)).replace(os.sep, "/")
            if f not in repo.units:
                continue
            msg = m.group(4)
            if "no required module provides package" in msg or "cannot find module providing" in msg or "missing go.sum" in msg:
                run.environment.append(msg[:200])
                continue
            fid = "build:%s:%s" % (f, re.sub(r"\d+", "N", msg)[:120])
            if fid not in run.failing:
                run.failures.append(Failure(fid, "build", self.name, "compile", msg, f, int(m.group(2)), int(m.group(3))))

    def _failure(self, repo, root, tid, text) -> Failure:
        pkg = tid.split("::")[0]
        f = Failure(tid, "test", self.name, "AssertionError", text.strip()[:2500])
        p = re.search(r"panic: (.+)", text)
        if p:
            f.type, f.msg = "panic", p.group(1)
        real = os.path.realpath(root)
        for m in re.finditer(r"(?m)^\s*(/[^\s:]+\.go):(\d+)", text):
            q = os.path.realpath(m.group(1))
            if q.startswith(real + os.sep):
                f.frames.insert(0, {"file": os.path.relpath(q, real), "line": int(m.group(2)), "func": ""})
        if not f.frames:
            for m in re.finditer(r"(?m)^\s+(\w+_test\.go):(\d+): ", text):
                f.frames.append({"file": os.path.normpath(os.path.join(pkg, m.group(1))), "line": int(m.group(2)), "func": tid.split("::")[1]})
        e = re.search(r"(?:expected|want)\s*:?\s*(.+)", text)
        a = re.search(r"(?:actual|got)\s*:?\s*(.+?)(?:[,;] ?(?:want|expected)|$)", text, re.M)
        f.expected, f.actual = e and e.group(1).strip(), a and a.group(1).strip()
        f.test_file = f.frames[0]["file"] if f.frames and is_test(f.frames[0]["file"]) else ""
        return f

    def checks(self, repo, root: str, timeout: float = 300) -> Run:
        run = Run()
        if not tool("go") or "go.mod" not in repo.files:
            return run
        r = execute([tool("go"), "build", "-o", os.devnull, "./..."], root, timeout, self._env(root))
        run.duration_s, run.frameworks = r["duration_s"], ["go build"]
        if r["rc"] != 0:
            self._diagnostics(repo, r["err"] + r["out"], run)
            if not run.failures and not run.environment:
                run.environment.append(r["err"].strip()[-200:])
        return run

    def accept(self, repo, root: str, timeout: float = 300) -> Optional[str]:
        # trials run without vet for speed, but plain ``go test`` also fails on vet findings
        r = execute([tool("go"), "test", "./..."], root, max(60, timeout), self._env(root)) if tool("go") and self.has_tests(repo) else {"rc": 0}
        return None if r["rc"] == 0 else "go test fails: %s" % " ".join((r["out"] + r["err"]).split())[:300]

    def coverage(self, repo, root: str, run: Run, timeout: float = 120):
        names = [t for t in run.tests if "/" not in t.split("::")[-1] and "::" in t]
        pick = [t for t in names if run.tests[t] == "fail"][:8] + [t for t in names if run.tests[t] == "pass"][:20]
        out, mod, tmp = {}, self._module(repo), confined.mkdtemp("kinora-gocov-")
        try:
            for t in pick:
                pkg, name = t.split("::")
                prof = os.path.join(tmp, "c.out")
                if os.path.exists(prof):
                    os.unlink(prof)
                execute([tool("go"), "test", "-vet=off", "-run", "^%s$" % name, "-coverpkg=./...", "-coverprofile=" + prof, "./" + pkg],
                        root, min(60, timeout), self._env(root))
                lines = set()
                if confined.own_file(prof):
                    for m in re.finditer(r"(?m)^(\S+):(\d+)\.\d+,(\d+)\.\d+ \d+ (\d+)$", confined.open_result(prof).read()):
                        f = m.group(1)[len(mod):].strip("/")
                        if int(m.group(4)) and f in repo.units:
                            lines |= {(f, l) for l in range(int(m.group(2)), int(m.group(3)) + 1)}
                if lines:
                    out[t] = lines
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return out

    def _pkg_symbols(self, repo, d: str) -> List[Symbol]:
        return [s for p, u in repo.units.items() if p.endswith(".go") and os.path.dirname(p) == d for s in u.symbols]

    def evidence(self, repo, f: Failure) -> List[Edit]:
        out, msg = [], f.msg
        file, line = f.file, f.line
        if f.kind != "build":
            top = f.frames[-1] if f.frames else None
            if top and top["file"] in repo.units and not protected(top["file"]) and re.search(r"index out of range|nil pointer|slice bounds|divide by zero", msg):
                out += self._guard(repo, top)
            return out + self.literal_edits(repo, f)
        here = os.path.dirname(file)
        if repo.units[file].error and not protected(file):
            return self.bracket_fixes(repo, file, line)

        def add(desc, new, w, where=None):
            if new and not protected(file):
                out.append(Edit(desc, {file: new}, "evidence", w, where or (file, line)))
        ls = repo.text(file).split("\n")
        m = re.search(r"undefined: (\w+)(?:\.(\w+))?", msg)
        if m and not m.group(2):
            name = m.group(1)
            if protected(file):
                for n in near(name, [s.name for s in self._pkg_symbols(repo, here)]):
                    out.append(Edit("restore the name %s (now %s)" % (name, n), self.rename(repo, n, name, self.editable(repo)), "evidence", .95))
                return out
            if name in GO_STD:
                add("import %s" % name, self._import(repo.text(file), GO_PATH.get(name, name)), .98)
            out += self.name_edits(repo, f, name, file, line, self.scope_names(repo, file, line) + [
                s.name for s in self._pkg_symbols(repo, here) if s.parent is None], .93, f.col)
        m = re.search(r"undefined: (\w+)\.(\w+)", msg)
        if m:
            imp = next((i for i in repo.units[file].imports if i.local == m.group(1)), None)
            for d in {os.path.dirname(p) for p in (self.resolve(repo, file, imp) if imp else [])}:
                for n in near(m.group(2), [s.name for s in self._pkg_symbols(repo, d) if s.exported and s.parent is None]):
                    if protected(file):
                        out.append(Edit("restore the name %s (now %s)" % (m.group(2), n), self.rename(repo, n, m.group(2), self.editable(repo)), "evidence", .95))
                    else:
                        ch = self.rename(repo, m.group(2), n, self.editable(repo))
                        out.append(Edit("use the current name %s for %s in %d file(s)" % (n, m.group(2), len(ch)), ch, "evidence", .95, (file, line)))
        m = re.search(r"(\w+) undefined \(type \S+ has no field or method \w+(?:, but does have (?:method|field) (\w+))?", msg)
        if m:
            pool = [m.group(2)] if m.group(2) else []
            pool += near(m.group(1), {s.name for u in repo.units.values() for s in u.symbols if s.kind == "method"} |
                         set(re.findall(r"(?m)^\s+(\w+)\s+[\w\[\]*.]+(?:\s*`.*)?$", "\n".join(repo.text(p) for p in self.editable(repo)))))
            for n in dict.fromkeys(pool):
                if protected(file):
                    out.append(Edit("restore the name %s (now %s)" % (m.group(1), n), self.rename(repo, n, m.group(1), self.editable(repo)), "evidence", .9))
                else:
                    add("use %s instead of %s" % (n, m.group(1)), self.replace_at(repo, file, line, m.group(1), n, f.col), .95)
        m = re.search(r'"([\w./-]+)" imported(?: as \w+)? and not used', msg)
        if m:
            add("remove the unused import %s" % m.group(1), "\n".join(ls[:line - 1] + ls[line:]), .97)
        m = re.search(r"declared and not used: (\w+)|(\w+) declared (?:and|but) not used", msg)
        if m:
            name = m.group(1) or m.group(2)
            sym = repo.units[file].enclosing(line)
            for l in range(line + 1, (sym.end if sym else line) + 1):      # it should have been used further down
                for e in self.mutants(repo, file, l):
                    if ": variable: " in e.desc and e.desc.endswith("-> " + name):
                        out.append(Edit(e.desc, e.changes, "evidence", .8, e.where))
            add("discard %s" % name, "\n".join(ls[:line - 1] + [re.sub(r"\b%s\b" % name, "_", ls[line - 1], count=1).replace("_ :=", "_ =")] + ls[line:]), .5)
        m = re.search(r"cannot use .+? \((?:\w+ ){0,3}of type (\S+?)\) as (\S+) value", msg) or re.search(r"mismatched types (\S+) and (\S+?)\)", msg)
        if m:
            types = [t for t in m.groups() if re.fullmatch(r"(u?int\d*|float\d+|string|byte|rune)", t)]
            for t in self._tokens(repo, file):
                if t.line == line and t.kind in ("id", "num"):
                    for ty in types:
                        add("convert %s to %s" % (t.text, ty), repo.text(file)[:t.start] + "%s(%s)" % (ty, t.text) + repo.text(file)[t.end:], .7)
        if re.search(r"(not enough|too many) arguments in call|missing return|cannot use|mismatched|invalid operation", msg) and not protected(file):
            out += [Edit(e.desc, e.changes, "evidence", e.weight * .8, e.where) for e in self.mutants(repo, file, line)]
        return out

    @staticmethod
    def _import(text: str, path: str) -> str:
        m = re.search(r"(?m)^import \(\n", text)
        if m:
            return text[:m.end()] + '\t"%s"\n' % path + text[m.end():]
        m = re.search(r'(?m)^(import "[^"]+"|package \w+)\n', text)
        return text[:m.end()] + ('' if m.group(1).startswith("import") else "\n") + 'import "%s"\n' % path + text[m.end():] if m else text

    def _guard(self, repo, top) -> List[Edit]:
        sym = repo.units[top["file"]].enclosing(top["line"])
        ls = repo.text(top["file"]).split("\n")
        if not sym:
            return []
        out = []
        m = re.search(r"\)\s*(\w+|\[\]\w+)\s*\{\s*$", ls[sym.line - 1])
        zero = {"int": "0", "float64": "0", "string": '""', "bool": "false"}.get(m.group(1), "nil") if m else None
        for p in sym.params[:2] if zero else []:
            for z in [zero] + (["-1", "1"] if zero == "0" else ["true"] if zero == "false" else []):
                out.append(Edit("return %s when %s is empty" % (z, p), {top["file"]: "\n".join(
                    ls[:sym.line] + ["\tif len(%s) == 0 {" % p, "\t\treturn %s" % z, "\t}"] + ls[sym.line:])}, "evidence", .45, (top["file"], sym.line)))
        return out


class RustAdapter(CLike):
    name = "rust"
    lang = "rust"
    exts = (".rs",)
    entry_rx = re.compile(r"(?m)^\s*(?:pub )?(?:async )?fn main\(\)")

    def unit_details(self, u: Unit, text: str, toks: List[Tok], pairs: Dict[int, int]) -> None:
        impls = []
        for k, t in enumerate(toks):
            nxt = toks[k + 1] if k + 1 < len(toks) else None
            if t.text == "impl":
                body, _ = self.body_end(toks, pairs, k + 1)
                if body is not None:
                    ids = [x.text for x in toks[k:body] if x.kind == "id" and x.text != "impl"]
                    impls.append((body, pairs[body], ids[ids.index("for") + 1] if "for" in ids[:-1] else ids[0] if ids else None))
            elif nxt is None or nxt.kind != "id":
                continue
            elif t.text == "fn":
                p = k + 2
                while p < len(toks) and toks[p].text != "(":
                    p += 1
                _, end = self.body_end(toks, pairs, pairs.get(p, p) + 1)
                owner = next((o for a, b, o in impls if a < k < b), None)
                u.symbols.append(Symbol(nxt.text, "method" if owner else "function", t.line, end, owner,
                                        self.params(toks, p, pairs.get(p, p)), k > 0 and toks[k - 1].text in ("pub", ")")))
            elif t.text in ("struct", "enum", "trait", "const", "static"):
                _, end = self.body_end(toks, pairs, k + 1)
                u.symbols.append(Symbol(nxt.text, "constant" if t.text in ("const", "static") else "type", t.line, end))
            elif t.text == "mod" and k + 2 < len(toks) and toks[k + 2].text == ";":
                u.imports.append(Import("mod " + nxt.text, [], t.line, 0, nxt.text))
            elif t.text == "use":
                e = k + 1
                while e < len(toks) and toks[e].text != ";":
                    e += 1
                path = "".join(x.text for x in toks[k + 1:e])
                m = re.match(r"(.*?)(?:::)?(?:\{(.*)\}|(\w+|\*))$", path)
                names = [(n, n) for n in re.findall(r"\w+", (m.group(2) or m.group(3) or "") if m else "")]
                u.imports.append(Import((m.group(1) if m else path) or path, names, t.line))

    def resolve(self, repo, rel: str, imp) -> List[str]:
        d = os.path.dirname(rel)
        stem = os.path.splitext(os.path.basename(rel))[0]
        if imp.module.startswith("mod "):
            base = d if stem in ("lib", "main", "mod") else d + "/" + stem
            parts = [imp.module[4:]]
        else:
            parts = imp.module.split("::")
            crate = re.search(r'(?m)^name\s*=\s*"([^"]+)"', repo.text_or_empty("Cargo.toml"))
            if parts[0] == "crate" or (crate and parts[0] == crate.group(1).replace("-", "_")):
                base, parts = "src", parts[1:] or ["lib"]
            elif parts[0] == "super":
                base, parts = d, parts[1:]
            else:
                return []
        out = []
        for i in range(len(parts), 0, -1):
            p = "/".join([base] + parts[:i]).lstrip("/")
            for c in (p + ".rs", p + "/mod.rs"):
                if c in repo.units:
                    return [c]
        return out

    def external(self, repo, rel: str, imp) -> Optional[str]:
        first = imp.module.split("::")[0]
        if imp.module.startswith("mod ") or first in ("std", "core", "alloc", "crate", "super", "self") or self.resolve(repo, rel, imp):
            return None
        return first if re.fullmatch(r"[a-z]\w*", first) and re.search(r"(?m)^%s\s*=" % re.escape(first).replace("_", "[_-]"),
                                                                     repo.text_or_empty("Cargo.toml")) else None

    def frozen_region(self, text: str) -> str:
        k = text.find("#[cfg(test)]")
        return text[k:] if k >= 0 else ""

    def has_tests(self, repo) -> bool:
        return bool(tool("cargo")) and "Cargo.toml" in repo.files

    def _cargo(self, root, args, timeout):
        home = os.path.expanduser("~")
        cargo = os.environ.get("CARGO_HOME", os.path.join(home, ".cargo"))
        if confined.on():
            cargo = confined.cargo_home(root, cargo)
        return execute([tool("cargo")] + args, root, timeout, {
            "CARGO_TARGET_DIR": os.path.join(os.path.dirname(os.path.realpath(root)), ".kinora-target"),
            "CARGO_HOME": cargo,
            "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", os.path.join(home, ".rustup")), "CARGO_INCREMENTAL": "1"})

    def run(self, repo, root: str, only=None, timeout: float = 300, each: float = 0) -> Run:
        names = sorted({o.split("::", 1)[1] for o in only if "::" in o}) if only else []
        r = self._cargo(root, ["test", "--offline", "--message-format=json", "--no-fail-fast", "--"] + names, timeout)
        run = Run(duration_s=r["duration_s"], frameworks=["cargo test"])
        plain = self._messages(repo, r["out"], run)
        run.tail = (plain + r["err"])[-3000:]
        target = "lib"
        order = iter(re.findall(r"(?m)^\s+(?:Running|Doc-tests) (?:unittests )?(\S+)", r["err"]))
        for line in plain.splitlines():
            if line.startswith("running "):
                target = next(order, target)
            m = re.match(r"test (.+?) \.\.\. (ok|FAILED|ignored)", line)
            if m:
                run.tests["%s::%s" % (target, m.group(1))] = {"ok": "pass", "FAILED": "fail"}.get(m.group(2), "skip")
        blocks = dict(re.findall(r"(?ms)^---- (.+?) stdout ----\n(.*?)(?=\n---- |\n\nfailures:|\Z)", plain))
        for tid in sorted(run.tests):
            if run.tests[tid] == "fail":
                text = blocks.get(tid.split("::", 1)[1], "")
                f = Failure(tid, "test", self.name, "panic", text.strip()[:2000])
                m = re.search(r"panicked at ([^\s:]+):(\d+):\d+:\n(.*)", text)
                if m:
                    f.frames, f.msg = [{"file": m.group(1).replace("\\", "/"), "line": int(m.group(2)), "func": ""}], m.group(3) + text[m.end():][:600]
                a, e = re.search(r"(?m)^\s*left: (.+)$", text), re.search(r"(?m)^\s*right: (.+)$", text)
                f.actual, f.expected = a and a.group(1), e and e.group(1)
                run.failures.append(f)
        if r.get("timeout"):
            run.error = "tests timed out"
        elif r["rc"] != 0 and not run.failures:
            run.error = (run.environment or ["cargo test failed: %s" % r["err"].strip()[-500:]])[0]
        return run

    def _messages(self, repo, out: str, run: Run) -> str:
        plain = []
        for line in out.splitlines():
            try:
                d = json.loads(line) if line.startswith("{") else None
            except ValueError:
                d = None
            if d is None:
                plain.append(line)
                continue
            msg = d.get("message") if d.get("reason") == "compiler-message" else None
            if not msg or msg.get("level") != "error":
                continue
            span = next((s for s in msg["spans"] if s["is_primary"]), None)
            if not span:
                continue
            f = Failure("build:%s:%s:%s" % (span["file_name"], (msg.get("code") or {}).get("code", ""), msg["message"][:120]), "build", self.name,
                        (msg.get("code") or {}).get("code") or "compile", msg["message"], span["file_name"].replace("\\", "/"),
                        span["line_start"], span["column_start"])
            for c in msg.get("children", []):
                for s in c.get("spans", []):
                    if s.get("suggested_replacement") is not None:
                        f.fixes.append({"file": s["file_name"], "a": s["byte_start"], "b": s["byte_end"], "new": s["suggested_replacement"],
                                        "why": c["message"], "sure": s.get("suggestion_applicability") == "MachineApplicable"})
            if f.id not in run.failing:
                run.failures.append(f)
        return "\n".join(plain)

    def checks(self, repo, root: str, timeout: float = 300) -> Run:
        return Run()                                   # cargo test compiles the same crate; a second build adds nothing

    def evidence(self, repo, f: Failure) -> List[Edit]:
        out: List[Edit] = []
        if f.kind != "build":
            return self.literal_edits(repo, f)
        if f.file in repo.units and repo.units[f.file].error:
            return self.bracket_fixes(repo, f.file, f.line)

        def add(rel, new, desc, w):
            fr = self.frozen_region(repo.text(rel))
            if not protected(rel) and rel in repo.units and new != repo.text(rel) and (not fr or fr in new):
                out.append(Edit(desc, {rel: new}, "evidence", w, (rel, f.line)))
        for x in f.fixes:
            if x["file"] in repo.units:
                raw = repo.text(x["file"]).encode()
                add(x["file"], (raw[:x["a"]] + x["new"].encode() + raw[x["b"]:]).decode(errors="replace"),
                    "compiler suggestion: %s" % x["why"][:100], .99 if x["sure"] else .9)
        m = re.search(r"cannot find (?:value|function|type|\w+) `(\w+)`|no (?:method|function|field|associated \w+)[^`]*named `(\w+)`|no `(\w+)` in|unresolved import `(?:\w+::)*(\w+)`", f.msg)
        if m and f.file in repo.units:
            name = next(g for g in m.groups() if g)
            pool = [s.name for u in repo.units.values() for s in u.symbols if u.language == self.name] + self.scope_names(repo, f.file, f.line)
            frozen = self.frozen_region(repo.text(f.file))
            in_test = protected(f.file) or (frozen and f.line > repo.text(f.file)[:repo.text(f.file).index(frozen)].count("\n"))
            if in_test:
                for n in near(name, pool):
                    out.append(Edit("restore the name %s (now %s)" % (name, n), self.rename(repo, n, name, self.editable(repo)), "evidence", .93))
            else:
                out += self.name_edits(repo, f, name, f.file, f.line, pool, .92, f.col)
        if f.type in ("E0308", "E0277", "E0061", "E0369") and f.file in repo.units and not protected(f.file):
            out += [Edit(e.desc, e.changes, "evidence", e.weight * .7, e.where) for e in self.mutants(repo, f.file, f.line)]
        return [e for e in out if e.changes]


register(GoAdapter())
register(RustAdapter())
