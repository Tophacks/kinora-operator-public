"""What the project says it does, as runnable checks: documented examples and documented or requested commands.

Tests are the acceptance criterion. Two situations need more than that:

    the tests do not decide      several different edits pass; the documentation's own examples can tell them apart
    there are no tests           the documentation's examples and the project's run command are then the only
                                 statement of what "works" means

Examples are read from docstrings, comments and Markdown: doctests, and lines such as ``slug("A b")`` returns ``"a-b"``.
Only calls of functions the project defines, with literal arguments, are taken. Everything runs in the throwaway copy."""
from __future__ import annotations

import ast
import json
import os
import re
import shlex
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .. import confined
from ..mind import code as mcode
from .adapters import Failure, Run, execute
from .model import Repo, is_test

DOC = re.compile(r"(?i)\.(md|rst|txt)$")
SAYS = r"\s*(?:==+|->|=>|→|returns?|gives?|yields?|is|should be|must be|must return|should return)\s*"
PROBE = r'''
import importlib, json, os, signal, sys, traceback
spec = json.loads(sys.argv[1]); sys.path[:1] = spec["path"]; out = []
class Slow(BaseException): pass
def boom(*a): raise Slow()
timed = hasattr(signal, "setitimer")
if timed: signal.signal(signal.SIGALRM, boom)
real, sink = sys.stdout, open(os.devnull, "w")
for mod, call, want in spec["examples"]:
    r = {"held": False}
    try:
        sys.stdout = sink
        if timed: signal.setitimer(signal.ITIMER_REAL, 3)
        ns = vars(importlib.import_module(mod)); exp = eval(want, {}, {})
        got = eval(call, dict(ns))
        r = {"held": bool(got == exp), "got": repr(got)[:300]}
    except Slow:
        r["type"], r["msg"] = "Timeout", "does not finish"
    except Exception as e:
        r["type"], r["msg"] = type(e).__name__, str(e)[:300]
        r["frames"] = [[os.path.relpath(os.path.realpath(f.filename), os.path.realpath(spec["root"])), f.lineno, f.name] for f in traceback.extract_tb(e.__traceback__)]
    finally:
        if timed: signal.setitimer(signal.ITIMER_REAL, 0)
        sys.stdout = real
    out.append(r)
json.dump(out, open(sys.argv[2], "w"))
'''


class Example:
    def __init__(self, file: str, line: int, rel: str, module: str, function: str, call: str, want: str):
        self.file, self.line, self.rel, self.module, self.function, self.call, self.want = file, line, rel, module, function, call, want

    @property
    def id(self) -> str:
        return "%s:%d %s" % (self.file, self.line, self.call)


def _balanced(text: str, start: int) -> int:
    """End of the call whose name starts at ``start``, or -1."""
    depth, quote, i = 0, "", text.index("(", start)
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i + 1
        elif c == "\n" and depth == 0:
            return -1
        i += 1
    return -1


def _literal(text: str) -> Optional[str]:
    """The longest literal at the start of ``text``."""
    text = text.split("\n")[0].strip().strip("`").strip()
    for end in range(len(text), 0, -1):
        part = text[:end].strip().rstrip("`").strip()
        if end < len(text) and not re.match(r"[\s,.;:)`]", text[end:]):
            continue
        try:
            ast.literal_eval(part)
            return part
        except (ValueError, SyntaxError, MemoryError, RecursionError, TypeError):
            continue
    return None


def documents(repo: Repo) -> List[str]:
    out = [f for f in repo.files if DOC.search(f) and not is_test(f) and not re.search(r"(?i)(^|/)(change(s|log)|history|news|licen[cs]e|requirements)[^/]*$", f)]
    return sorted(out, key=lambda f: (f.count("/"), "readme" not in f.lower(), f))[:30]


def examples(repo: Repo, limit: int = 60) -> List[Example]:
    """Documented calls of project functions with the value the documentation gives for them (Python)."""
    home: Dict[str, List[str]] = {}
    for p, u in repo.units.items():
        if u.language == "python" and not is_test(p) and not u.error:
            for s in u.symbols:
                if s.kind == "function" and s.parent is None:
                    home.setdefault(s.name, []).append(p)
    out: List[Example] = []
    seen = set()

    def scan(file: str, text: str, first: int, prefer: Optional[str]) -> None:
        for m in re.finditer(r"(?<![\w.])((?:\w+\.)*)(\w+)\(", text):
            name = m.group(2)
            places = [prefer] if prefer in home.get(name, ()) else home.get(name, [])
            if len(places) != 1:
                continue
            end = _balanced(text, m.start(2))
            if end < 0:
                continue
            call, rest = " ".join(text[m.start(2):end].split()), text[end:]
            head = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
            if re.search(r">>>\s*$", head):
                want = _literal(rest.lstrip(" \t")[1:]) if rest.lstrip(" \t")[:1] == "\n" else None
            else:
                r = re.match(r"`{0,2}" + SAYS + r"`{0,2}", rest) or re.match(r"\s*#\s*(?:->|=>|==)?\s*", rest)
                want = _literal(rest[r.end():]) if r else None
            if want is None:
                continue
            try:
                tree = ast.parse(call, mode="eval").body
                [ast.literal_eval(a) for a in tree.args]
                [ast.literal_eval(k.value) for k in tree.keywords]
            except (ValueError, SyntaxError, AttributeError, TypeError, RecursionError):
                continue
            rel = places[0]
            mod = repo.adapter(rel)._dotted(repo, rel, rel)
            if (mod, call) not in seen:
                seen.add((mod, call))
                out.append(Example(file, first + text.count("\n", 0, m.start()), rel, mod, name, call, want))
    for f in documents(repo):
        scan(f, repo.text_or_empty(f), 1, None)
    for p, u in sorted(repo.units.items()):
        if u.language != "python" or u.error or is_test(p):
            continue
        try:
            tree = ast.parse(repo.text(p))
        except (SyntaxError, ValueError):
            continue
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                d = ast.get_docstring(n)
                if d:
                    scan(p, d, n.body[0].lineno, p)
        for i, l in enumerate(repo.text(p).split("\n")):
            if "#" in l and "(" in l.split("#", 1)[1]:
                scan(p, l.split("#", 1)[1], i + 1, p)
    return out[:limit]


def check(repo: Repo, root: str, exs: Sequence[Example], timeout: float = 30) -> Run:
    """Evaluate documented examples; the outcome looks like that of a test run."""
    run = Run(frameworks=["documented examples"])
    if not exs:
        return run
    path = [root] + ([os.path.join(root, "src")] if os.path.isdir(os.path.join(root, "src")) else [])
    with confined.folder("kinora-doc-") as tmp:
        script, out = os.path.join(tmp, "probe.py"), os.path.join(tmp, "out.json")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(PROBE)
        r = mcode.run_limited([mcode.python_for(root), script, json.dumps({"path": path, "root": root, "examples": [
            [e.module, e.call, e.want] for e in exs]}), out], root, timeout)
        run.duration_s = r["duration_s"]
        try:
            with confined.open_result(out) as fh:
                got = json.load(fh)
        except (OSError, ValueError):
            got = [{"held": False, "type": "Error", "msg": (r["err"] or "").strip()[-300:]}] * len(exs)
    for e, g in zip(exs, got):
        run.tests[e.id] = "pass" if g["held"] else "fail"
        if not g["held"]:
            frames = [{"file": f, "line": l, "fn": n} for f, l, n in g.get("frames", []) if f in repo.units]
            run.failures.append(Failure(e.id, "test", "python", g.get("type", "AssertionError"),
                                        g.get("msg") or "documented as %s, but it is %s" % (e.want, g.get("got")),
                                        frames=frames, expected=e.want if "got" in g else None, actual=g.get("got")))
    return run


# ---- commands ------------------------------------------------------------------------------------------------------------
RUNNERS = {"python", "python3", "node", "go", "cargo", "pytest", "npm", "deno", "sh", "bash", "make"}
HARMLESS = {"go": {"run", "test", "build", "vet"}, "cargo": {"run", "test", "build", "check"}, "npm": {"test", "start", "run"}}
RISKY = re.compile(r"(?i)[;&|<>$`*]|\b(rm|install|deploy|publish|push|release|migrate|drop|delete|destroy|reset|prod(uction)?|sudo|curl|wget|uninstall)\b")


def safe(cmd: str) -> Optional[List[str]]:
    """The command as an argument list if it only runs project code and is not of a kind that changes other systems."""
    if RISKY.search(cmd):
        return None
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return None
    if not argv or os.path.basename(argv[0]) not in RUNNERS or len(argv) < 2 and argv[0] != "pytest":
        return None
    if argv[0] in HARMLESS and argv[1] not in HARMLESS[argv[0]]:
        return None
    return argv


def commands_in(text: str) -> List[str]:
    """Commands a request or a document names: in backticks, or on a line of their own in a code block."""
    found = re.findall(r"`([^`\n]+)`", text or "") + re.findall(r"(?m)^\s*\$ ([^\n]+)$", text or "")
    # without a marker it may be a sentence: "make the tests pass", "go on", "python code is broken"
    found += [c for c in re.findall(r"(?m)^\s*((?:python3?|node|go|cargo|pytest|npm|make|sh|bash) [^\n]+)$", text or "")
              if re.match(r"make [\w-]+$|(python3?|node|sh|bash|pytest) (-|\S*[./]\w)|(go|cargo|npm) \w+( \S*[-./]\S*)*$", c)]
    found += re.findall(r"\b((?:python3?|node) (?:-m [\w.]+|[\w./-]*[./]\w+)(?: --?[\w-]+| [\w./-]+\.\w+)*)(?=[\s.,;)]|$)", text or "")
    found = list(dict.fromkeys(re.sub(r"^\$ ", "", c.strip()) for c in found))
    quoted = set(re.findall(r"`([^`\n]+)`", text or ""))         # a part of a quoted command is not another command
    return [c for c in found if safe(c) and not any(c != q and q.startswith(c) for q in quoted)]


def documented_commands(repo: Repo) -> List[Tuple[str, Optional[str]]]:
    """(command, expected output or None) from the documentation. The output is known when a session is shown with '$'."""
    out: Dict[str, Optional[str]] = {}
    for f in documents(repo):
        for block in re.findall(r"(?ms)^```[^\n]*\n(.*?)^```", repo.text_or_empty(f)):
            ls = block.rstrip("\n").split("\n")
            for i, l in enumerate(ls):
                m = re.match(r"\s*(\$ )?(.+?)(?:\s{2,}#.*)?$", l)
                if m and safe(m.group(2)):
                    says = []
                    for x in ls[i + 1:] if m.group(1) else ():
                        if x.startswith("$ "):
                            break
                        says.append(x)
                    out.setdefault(m.group(2), "\n".join(says).strip() or None)
    # in a sentence: Run `python greet.py Ann`; it prints `Hello Ann`.
    for f in documents(repo):
        for m in re.finditer(r"`([^`\n]+)`([^`\n]{0,60}?\b(?:prints?|outputs?|shows?|writes?|displays?)\b[^`\n]{0,12}`([^`\n]+)`)?", repo.text_or_empty(f)):
            if safe(m.group(1)) and m.group(1) not in out:
                out[m.group(1)] = m.group(3)
    return list(out.items())[:6]


def run_command(repo: Repo, root: str, cmd: str, want: Optional[str] = None, timeout: float = 60) -> Run:
    """A command as a test: it has to exit with 0 and, where the documentation shows its output, print that."""
    argv = safe(cmd) or []
    if argv[:1] in (["python"], ["python3"]):
        argv[0] = mcode.python_for(root)
    elif argv[:1] == ["pytest"]:
        argv = [mcode.python_for(root), "-m", "pytest"] + argv[1:]
    env = {"PYTHONPATH": os.path.join(root, "src")} if os.path.isdir(os.path.join(root, "src")) else None
    r = execute(argv, root, timeout, env)
    run = Run(frameworks=["command"], duration_s=r["duration_s"])
    good = r["rc"] == 0 and (want is None or _same(r["out"], want))
    run.tests["$ " + cmd] = "pass" if good else "fail"
    if good:
        return run
    text = (r["out"] + "\n" + r["err"])[-6000:]
    frames = [{"file": f, "line": int(n), "fn": fn} for p, n, fn in re.findall(r'File "([^"]+)", line (\d+), in (\S+)', r["err"])
              for f in [os.path.relpath(os.path.realpath(os.path.join(root, p)), os.path.realpath(root))] if f in repo.units]
    last = re.findall(r"(?m)^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning|Iteration))(?:: (.*))?$", r["err"])
    typ, msg = (last[-1][0].split(".")[-1], last[-1][1]) if last else ("Timeout" if r.get("timeout") else "ExitCode", text.strip()[-300:])
    if r["rc"] == 0:
        typ, msg = "AssertionError", "the output differs from the documented output"
    ext = os.path.splitext(next((a for a in argv[1:] if "." in a), ""))[1]
    lang = {"go": "go", "cargo": "rust", "node": "javascript"}.get(os.path.basename(argv[0]), getattr(repo.by_ext.get(ext), "name", "python"))
    if not frames:
        frames = [{"file": f, "line": int(n), "fn": ""} for f, n in re.findall(r"([\w./-]+\.(?:js|mjs|cjs|ts|go|rs)):(\d+)", text)
                  for f in [os.path.relpath(os.path.realpath(os.path.join(root, f)), os.path.realpath(root))] if f in repo.units][::-1]
    run.failures.append(Failure("$ " + cmd, "test", lang, typ, msg, frames=frames, expected=repr(want) if want and r["rc"] == 0 else None,
                                actual=repr(r["out"].strip()) if want and r["rc"] == 0 else None))
    return run


def _same(got: str, want: str) -> bool:
    norm = lambda s: [" ".join(l.split()) for l in s.strip().split("\n")]
    g, w = norm(got), norm(want)
    return g == w or ("..." in w and all(l in g for l in w if l != "..."))


class Oracle:
    """The extra checks of one project: which exist, which count as tests, and which only advise."""

    def __init__(self, repo: Repo, commands: Iterable[str] = (), tests: bool = True):
        self.examples = examples(repo)
        self.commands: List[Tuple[str, Optional[str]]] = [(c, None) for c in commands if safe(c)]
        self.binding = not tests                                      # no tests: the documentation defines "works"
        if self.binding and not self.commands:
            self.commands = documented_commands(repo)

    def __bool__(self) -> bool:
        return bool(self.commands or self.binding and self.examples)

    def run(self, repo: Repo, root: str, timeout: float = 60) -> Run:
        total = check(repo, root, self.examples, timeout) if self.binding and self.examples else Run()
        for c, want in self.commands:
            total.merge(run_command(repo, root, c, want, timeout))
        return total
