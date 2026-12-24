"""Python: ``ast`` units, per-test results and coverage for unittest and pytest, error-driven and AST-guided edits.

Edits splice source spans, so comments and formatting outside the changed expression stay as they were."""
from __future__ import annotations

import ast
import builtins
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .. import confined
from ..mind import code as mcode
from ..mind.text import edit_distance
from .adapters import Adapter, Edit, Failure, Run, register
from .model import Import, Symbol, Unit, is_test, protected

RUNNER = r'''
import json, os, signal, sys, time, traceback
if sys.argv[1] == "--serve":
    # Preload the test framework once, then fork a clean child per request. Project code is only ever imported in
    # the children, so no state leaks from one trial to the next.
    import unittest
    if sys.argv[2].startswith("pytest"):
        try:
            import pytest, _pytest.assertion.rewrite, _pytest.python, _pytest.unittest  # noqa: F401
            # one empty session loads the plugins and the assertion machinery that every trial would load again
            import tempfile
            with tempfile.TemporaryDirectory() as empty:
                keep, null = [os.dup(1), os.dup(2)], os.open(os.devnull, os.O_WRONLY)
                os.dup2(null, 1)
                os.dup2(null, 2)
                path = list(sys.path)
                with open(os.path.join(empty, "test_kinora_warm.py"), "w") as fh:
                    fh.write("def test_warm():\n    assert 1 + 1 == 3\n")
                with open(os.path.join(empty, "pytest.ini"), "w") as fh:
                    fh.write("[pytest]\n")
                try:
                    pytest.main(["-q", "-p", "no:cacheprovider", "--rootdir", empty, "-c", os.path.join(empty, "pytest.ini"), empty])
                finally:
                    sys.stdout.flush()
                    sys.stderr.flush()
                    os.dup2(keep[0], 1)
                    os.dup2(keep[1], 2)
                    sys.path[:] = path
                    sys.modules.pop("test_kinora_warm", None)
        except (ImportError, OSError):
            pass
    print("ready", flush=True)
    for line in iter(sys.stdin.readline, ""):
        req = json.loads(line)
        pid = os.fork()
        if pid == 0:
            os.setsid()
            sys.argv = [sys.argv[0], json.dumps(req)]
            sys.stdin = open(os.devnull)
            fd = os.open(req["log"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.dup2(fd, 1)
            os.dup2(fd, 2)
            null = os.open(os.devnull, os.O_RDONLY)
            os.dup2(null, 0)
            sys.path[1:1] = req["path"]
            os.environ["PYTHONPATH"] = os.pathsep.join(req["path"])
            break
        deadline, code = time.time() + req["timeout"], None
        while time.time() < deadline:
            done, st = os.waitpid(pid, os.WNOHANG)
            if done:
                code = st
                break
            time.sleep(0.003)
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
        if code is None:
            os.waitpid(pid, 0)
        print("timeout" if code is None else "done %d" % code, flush=True)
    else:
        sys.exit(0)
cfg = json.loads(sys.argv[1])
root = os.path.realpath(cfg["root"])
os.chdir(root)
sys.path[0:1] = [p for p in cfg["path"]]
tests, fails, cov, times = {}, {}, {}, {}
cur = None
cache = {}

class TestTimeout(BaseException):
    pass

def rel_of(raw):
    if raw not in cache:
        r = None
        if raw and not raw.startswith("<"):
            f = os.path.realpath(raw)
            if f.startswith(root + os.sep):
                r = os.path.relpath(f, root).replace(os.sep, "/")
                if {"site-packages", ".venv", "venv", "node_modules"} & set(r.split("/")):
                    r = None
        cache[raw] = r
    return cache[raw]

def tracer(frame, event, arg):
    rel = rel_of(frame.f_code.co_filename)
    if rel is None:
        return None
    if cur is not None:
        cov.setdefault(cur, set()).add((rel, frame.f_lineno))
    return tracer

def describe(exc, tb=None):
    frames, e, seen = [], exc, set()
    while type(e).__name__ == "CollectError" and e.__cause__ is not None:
        e = e.__cause__
    if tb is None or e is not exc:
        tb = e.__traceback__
    for f, l in traceback.walk_tb(tb):
        rel = rel_of(f.f_code.co_filename)
        if rel:
            frames.append({"file": rel, "line": l, "func": f.f_code.co_name})
    if isinstance(e, SyntaxError) and e.filename and rel_of(e.filename):
        frames.append({"file": rel_of(e.filename), "line": e.lineno or 1, "func": "<syntax>"})
    msg = str(e)
    return {"type": type(e).__name__, "msg": msg[:6000], "frames": frames[-40:]}

def begin(tid):
    global cur
    cur = tid
    times[tid] = time.time()
    if cfg.get("each") and hasattr(signal, "setitimer"):
        def boom(*a):
            raise TestTimeout("test exceeded %ss" % cfg["each"])
        signal.signal(signal.SIGALRM, boom)
        signal.setitimer(signal.ITIMER_REAL, cfg["each"])
    if cfg.get("cover"):
        sys.settrace(tracer)

if cfg.get("log") and cfg.get("each") and hasattr(signal, "setitimer"):
    # a test with an alarm of its own must not switch off or outlast the limit of a trial
    def alarm(n, real=signal.setitimer):
        real(signal.ITIMER_REAL, min(n, cfg["each"]) if n else cfg["each"])
        return 0
    signal.alarm = alarm

def finish(tid):
    global cur
    sys.settrace(None)
    if cfg.get("each") and hasattr(signal, "setitimer"):
        signal.setitimer(signal.ITIMER_REAL, 0)
    cur = None
    times[tid] = time.time() - times[tid]

error = None
only = cfg.get("only")
if cfg["mode"] == "pytest if installed":
    import importlib.util
    cfg["mode"] = "pytest" if importlib.util.find_spec("pytest") else "unittest"
if cfg["mode"] == "pytest":
    try:
        import pytest
    except ImportError:
        pytest = None
        error = "this project's tests need pytest, which is not installed for %s" % sys.executable
    if pytest is not None:
        class Plugin:
            @pytest.hookimpl(hookwrapper=True)
            def pytest_runtest_protocol(self, item):
                begin(item.nodeid)
                yield
                finish(item.nodeid)
            @pytest.hookimpl(hookwrapper=True)
            def pytest_runtest_makereport(self, item, call):
                out = yield
                rep = out.get_result()
                if rep.failed and call.excinfo is not None:
                    fails.setdefault(item.nodeid, describe(call.excinfo.value, call.excinfo.tb))
                if rep.failed:
                    tests[item.nodeid] = "fail"
                elif rep.when == "call" and rep.passed:
                    tests.setdefault(item.nodeid, "pass")
                elif rep.skipped:
                    tests.setdefault(item.nodeid, "skip")
            def pytest_exception_interact(self, node, call, report):
                if report.when == "collect":
                    tests[node.nodeid] = "fail"
                    fails[node.nodeid] = describe(call.excinfo.value)
        def run(args):
            try:
                return pytest.main(args, plugins=[Plugin()])
            except Exception as e:                    # e.g. the project closed the captured streams; results are kept
                return 1 if tests else 3
        rc = run(["-q", "-p", "no:cacheprovider", "--no-header", "--continue-on-collection-errors"]
                 + (["--tb=no", "-p", "no:unraisableexception", "-p", "no:threadexception"] if cfg.get("log") else []) + (only or []))
        if int(rc) in (3, 4) and not fails:
            error = "pytest could not run (exit %d)" % int(rc)
else:
    import unittest
    loader = unittest.TestLoader()
    suites = []
    for start, top, names in cfg["discover"]:
        for n in names:
            try:
                suites.append(loader.discover(start, pattern=n, top_level_dir=top))
            except Exception as e:
                tid = "discover." + n
                tests[tid] = "fail"
                fails[tid] = describe(e)
    def flat(s):
        for t in s:
            if isinstance(t, unittest.TestSuite):
                yield from flat(t)
            else:
                yield t
    class R(unittest.TestResult):
        def _bad(self, test, err):
            tid = getattr(test, "test_case", test).id()
            tests[tid] = "fail"
            fails.setdefault(tid, describe(err[1], err[2]))
        def addError(self, test, err):
            self._bad(test, err)
        addFailure = addError
        def addSubTest(self, test, sub, err):
            if err is not None:
                self._bad(test, err)
        def addSuccess(self, test):
            tests.setdefault(test.id(), "pass")
        def addSkip(self, test, reason):
            tests.setdefault(test.id(), "skip")
        def addExpectedFailure(self, test, err):
            tests.setdefault(test.id(), "pass")
        def addUnexpectedSuccess(self, test):
            tests[test.id()] = "fail"
            fails[test.id()] = {"type": "UnexpectedSuccess", "msg": "", "frames": []}
        def startTest(self, test):
            begin(test.id())
        def stopTest(self, test):
            finish(test.id())
    seen, chosen = set(), unittest.TestSuite()
    for s in suites:
        def pick(node):
            out = unittest.TestSuite() if type(node) is not unittest.TestSuite else type(node)()
            for t in node:
                if isinstance(t, unittest.TestSuite):
                    out.addTest(pick(t))
                elif t.id() not in seen and (only is None or t.id() in only):
                    seen.add(t.id())
                    out.addTest(t)
            return out
        chosen.addTest(pick(s))
    chosen.run(R())
json.dump({"tests": tests, "fails": fails, "cov": {k: sorted(v) for k, v in cov.items()}, "times": times,
           "error": error, "mode": cfg["mode"]}, open(cfg["out"], "w"))
if cfg.get("log"):
    sys.stdout.flush()
    os._exit(0)
'''

#: Modules the fork server holds before project code runs. A project that ships one of these is run without it.
PRELOADED = mcode.STDLIB | {"pytest", "_pytest", "pluggy", "iniconfig", "packaging", "pygments", "exceptiongroup", "tomli",
                            "attr", "attrs", "py", "typing_extensions"}


class Server:
    """A fork server for one sandbox (POSIX). Only the repair search uses it; verification starts new processes."""

    def __init__(self, python: str, root: str, mode: str):
        self.tmp = confined.mkdtemp("kinora-pyserve-")
        self.sandbox: Any = None
        script = os.path.join(self.tmp, "run_tests.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(RUNNER)
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": root, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
               "CI": "1", "NO_COLOR": "1"}
        if confined.on():
            self._isolated(python, script, root, mode, env)
            return
        self.p = subprocess.Popen([python, script, "--serve", mode], cwd=root, env=env, text=True, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, preexec_fn=mcode._limits(7200, 2048))
        self.ok = self.p.stdout.readline().strip() == "ready"

    def _isolated(self, python: str, script: str, root: str, mode: str, env: Dict[str, str]) -> None:
        """The whole server in one sandbox. It has no standard input there, so requests and answers go through two named pipes,
        opened here before any project code runs."""
        ask, answer = os.path.join(self.tmp, "ask"), os.path.join(self.tmp, "answer")
        os.mkfifo(ask, 0o600)
        os.mkfifo(answer, 0o600)
        self.ask_fd, self.answer_fd, self.got = os.open(ask, os.O_RDWR), os.open(answer, os.O_RDWR | os.O_NONBLOCK), b""
        argv = ["sh", "-c", 'exec "$0" "$1" --serve "$2" <"$3" >"$4" 2>/dev/null', python, script, mode, ask, answer]
        try:
            self.sandbox = confined.start_helper(argv, python, root, env)
        except OSError:
            self._close_pipes()
            raise
        self.ok = self._line(30) == "ready"

    def _line(self, timeout: float) -> str:
        """The next line of the server, or "" when it is late or gone."""
        end = time.monotonic() + timeout
        while b"\n" not in self.got:
            if time.monotonic() > end or self.sandbox.poll() is not None or len(self.got) > 4096:
                return ""
            if select.select([self.answer_fd], [], [], 0.2)[0]:
                self.got += os.read(self.answer_fd, 4096)
        line, self.got = self.got.split(b"\n", 1)
        return line.decode("utf-8", "replace").strip()

    def _close_pipes(self) -> None:
        os.close(self.ask_fd)
        os.close(self.answer_fd)

    def ask(self, cfg: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        t0 = time.monotonic()
        log = os.path.join(self.tmp, "log")
        request = json.dumps(dict(cfg, log=log, timeout=timeout)) + "\n"
        try:
            if self.sandbox is not None:
                data = request.encode()
                while data:
                    if not select.select([], [self.ask_fd], [], 5)[1]:
                        raise OSError("the test server does not read")
                    data = data[os.write(self.ask_fd, data[:4096]):]
                reply = self._line(timeout + 15).split()
            else:
                self.p.stdin.write(request)
                self.p.stdin.flush()
                reply = self.p.stdout.readline().split()
        except OSError:
            reply = []
        self.ok = bool(reply)
        try:
            with confined.open_result(log) as fh:
                text = fh.read()[-20000:]
        except OSError:
            text = ""
        return {"rc": 0 if reply[:1] == ["done"] else -9, "out": text, "err": "", "timeout": reply[:1] == ["timeout"],
                "duration_s": round(time.monotonic() - t0, 3)}

    def close(self) -> None:
        if self.sandbox is not None:
            self.sandbox.kill()
            self._close_pipes()
            shutil.rmtree(self.tmp, ignore_errors=True)
            return
        try:
            self.p.stdin.close()
            self.p.wait(timeout=5)
        except (OSError, subprocess.SubprocessError):
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

_BUILTINS = set(dir(builtins))
#: (module, name) -> (module, name): standard-library names that moved. Removed names without a replacement are
#: reported by deps.py instead.
MOVED = {("collections", n): ("collections.abc", n) for n in (
    "Mapping", "MutableMapping", "Sequence", "MutableSequence", "Iterable", "Iterator", "Callable", "Set",
    "MutableSet", "Hashable", "Sized", "Container", "Generator", "KeysView", "ValuesView", "ItemsView")}
MOVED.update({("fractions", "gcd"): ("math", "gcd"), ("inspect", "getargspec"): ("inspect", "getfullargspec"),
              ("time", "clock"): ("time", "perf_counter"), ("cgi", "escape"): ("html", "escape")})


# ---- understanding -----------------------------------------------------------------------------------------
class _Units(ast.NodeVisitor):
    def __init__(self, u: Unit):
        self.u, self.parents = u, []

    def _func(self, n):
        a = n.args
        params = [x.arg for x in getattr(a, "posonlyargs", []) + a.args] + (["*" + a.vararg.arg] if a.vararg else []) + \
            [x.arg for x in a.kwonlyargs] + (["**" + a.kwarg.arg] if a.kwarg else [])
        cls = self.parents[-1] if self.parents and self.parents[-1][0] == "class" else None
        self.u.symbols.append(Symbol(n.name, "method" if cls else "function", n.lineno, n.end_lineno,
                                     cls[1] if cls else (self.parents[-1][1] if self.parents else None), params,
                                     not n.name.startswith("_")))
        self.parents.append(("function", n.name))
        self.generic_visit(n)
        self.parents.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = _func

    def visit_ClassDef(self, n):
        self.u.symbols.append(Symbol(n.name, "class", n.lineno, n.end_lineno, None, [], not n.name.startswith("_")))
        self.parents.append(("class", n.name))
        self.generic_visit(n)
        self.parents.pop()

    def visit_Assign(self, n):
        if not self.parents or self.parents[-1][0] == "class":
            for t in n.targets:
                if isinstance(t, ast.Name):
                    self.u.symbols.append(Symbol(t.id, "constant", n.lineno, n.end_lineno, self.parents[-1][1] if self.parents else None, [],
                                                 t.id[0] != "_"))
        self.generic_visit(n)

    def visit_AnnAssign(self, n):
        if not self.parents and isinstance(n.target, ast.Name):
            self.u.symbols.append(Symbol(n.target.id, "constant", n.lineno, n.end_lineno))
        self.generic_visit(n)

    def visit_Import(self, n):
        for a in n.names:
            self.u.imports.append(Import(a.name, [], n.lineno, 0, a.asname or a.name.split(".")[0]))

    def visit_ImportFrom(self, n):
        self.u.imports.append(Import(n.module or "", [(a.name, a.asname or a.name) for a in n.names], n.lineno,
                                     n.level))

    def visit_Call(self, n):
        f = n.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        if name:
            self.u.calls.append((name, n.lineno))
        self.generic_visit(n)


# ---- source spans ---------------------------------------------------------------------------------------------
class Spans:
    """Splice text by AST node position (AST columns are UTF-8 byte offsets)."""

    def __init__(self, text: str):
        self.raw = text.encode("utf-8")
        self.starts = [0]
        for i, b in enumerate(self.raw):
            if b == 10:
                self.starts.append(i + 1)

    def at(self, line: int, col: int) -> int:
        return self.starts[line - 1] + col

    def span(self, n) -> Tuple[int, int]:
        return self.at(n.lineno, n.col_offset), self.at(n.end_lineno, n.end_col_offset)

    def src(self, n) -> str:
        a, b = self.span(n)
        return self.raw[a:b].decode("utf-8")

    def put(self, a: int, b: int, new: str) -> str:
        return (self.raw[:a] + new.encode("utf-8") + self.raw[b:]).decode("utf-8")


CMP = {ast.Lt: ("<", [("<=", 1.0), (">", .7), (">=", .4)]), ast.LtE: ("<=", [("<", 1.0), (">=", .7), (">", .4)]),
       ast.Gt: (">", [(">=", 1.0), ("<", .7), ("<=", .4)]), ast.GtE: (">=", [(">", 1.0), ("<=", .7), ("<", .4)]),
       ast.Eq: ("==", [("!=", .9), (">=", .5), ("<=", .5), ("<", .5), (">", .5)]), ast.NotEq: ("!=", [("==", .9), ("<", .25), (">", .25)]),
       ast.Is: ("is", [("is not", .9)]), ast.IsNot: ("is not", [("is", .9)]),
       ast.In: ("in", [("not in", .9)]), ast.NotIn: ("not in", [("in", .9)])}
BIN = {ast.Add: ("+", [("-", .9), ("*", .4)]), ast.Sub: ("-", [("+", .9), ("*", .2), ("%", .2), ("/", .2)]),
       ast.Mult: ("*", [("/", .5), ("//", .5), ("+", .5), ("**", .4)]), ast.Div: ("/", [("//", .9), ("*", .6), ("%", .3)]),
       ast.FloorDiv: ("//", [("/", .9), ("*", .4), ("%", .6)]), ast.Mod: ("%", [("//", .7), ("/", .4)]),
       ast.Pow: ("**", [("*", .7)]), ast.BitAnd: ("&", [("|", .8), ("^", .4)]), ast.BitOr: ("|", [("&", .8), ("^", .4)]),
       ast.BitXor: ("^", [("&", .6), ("|", .6)]), ast.LShift: ("<<", [(">>", .8)]), ast.RShift: (">>", [("<<", .8)])}
#: Function families whose members are commonly confused.
FAMILIES = [("min", "max"), ("any", "all"), ("sum", "len", "max"), ("floor", "ceil", "round"), ("append", "extend"),
            ("upper", "lower", "swapcase"), ("startswith", "endswith"), ("strip", "lstrip", "rstrip"),
            ("find", "rfind", "index"), ("keys", "values", "items"), ("union", "intersection", "difference"),
            ("ljust", "rjust"), ("split", "rsplit"), ("islower", "isupper"), ("isdigit", "isalpha", "isalnum"),
            ("add", "discard"), ("appendleft", "append"), ("popleft", "pop"), ("sin", "cos"), ("int", "round", "float"),
            ("sorted", "list", "set"), ("permutations", "combinations"), ("bisect_left", "bisect_right"),
            ("setdefault", "get"), ("days", "seconds")]


def local_names(fn) -> List[str]:
    if fn is None:
        return []
    out = [a.arg for a in fn.args.args + fn.args.kwonlyargs if a.arg not in ("self", "cls")]
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id not in out:
            out.append(n.id)
    return out


def py_mutants(text: str, line: int) -> List[Tuple[str, str, float]]:
    """(description, new text, weight) for single edits of the code on one line."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    sp = Spans(text)
    out: List[Tuple[str, str, float]] = []
    parent: Dict[ast.AST, ast.AST] = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n
    fn = None
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= line <= n.end_lineno:
            if fn is None or n.lineno >= fn.lineno:
                fn = n
    names = local_names(fn)
    ints = sorted({c.value for c in ast.walk(fn or tree) if isinstance(c, ast.Constant) and type(c.value) is int})
    strs = sorted({c.value for c in ast.walk(fn or tree) if isinstance(c, ast.Constant) and type(c.value) is str
                   and len(c.value) < 40})
    near_by = [c for c in ast.walk(fn or tree) if isinstance(c, (ast.Call, ast.Attribute)) and abs(c.lineno - line) < 12]
    reuse = list(dict.fromkeys(s for c in near_by for s in [sp.src(c)] if len(s) < 25 and "\n" not in s and (
        isinstance(c, ast.Call) and c.args or isinstance(c, ast.Attribute) and isinstance(c.ctx, ast.Load) and not (
            isinstance(parent.get(c), ast.Call) and parent[c].func is c))))[:6]
    self_attrs = sorted({a.attr for a in ast.walk(tree) if isinstance(a, ast.Attribute)
                         and isinstance(a.value, ast.Name) and a.value.id == "self"})

    def add(desc, a, b, new, w):
        old = sp.raw[a:b].decode("utf-8")
        if new != old:
            out.append(("%s: %s -> %s" % (desc, " ".join(old.split())[:60], " ".join(new.split())[:60]), sp.put(a, b, new), w))

    def between(x, y, tok):
        a, b = sp.span(x)[1], sp.span(y)[0]
        m = re.search(r"\s+".join(map(re.escape, tok.split())), sp.raw[a:b].decode("utf-8"))
        return (a + len(sp.raw[a:b].decode("utf-8")[:m.start()].encode()),
                a + len(sp.raw[a:b].decode("utf-8")[:m.end()].encode())) if m else None

    def paren(n):
        s = sp.src(n)
        return s if isinstance(n, (ast.Name, ast.Constant, ast.Call, ast.Attribute, ast.Subscript, ast.List, ast.Tuple)) \
            else "(%s)" % s
    # before Python 3.12 the positions of nodes inside an f-string are not source positions
    in_format = {id(x) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for x in ast.walk(n)}
    for n in ast.walk(tree):
        if getattr(n, "lineno", None) != line or id(n) in in_format:
            continue
        up = parent.get(n)
        if isinstance(n, ast.Compare):
            left = n.left
            for op, right in zip(n.ops, n.comparators):
                tok, alts = CMP[type(op)]
                s = between(left, right, tok)
                if s:
                    for new, w in alts:
                        add("comparison", s[0], s[1], new, w)
                left = right
        elif isinstance(n, ast.BinOp) and type(n.op) in BIN:
            tok, alts = BIN[type(n.op)]
            s = between(n.left, n.right, tok)
            a, b = sp.span(n)
            if s:
                for new, w in alts:
                    add("operator", s[0], s[1], new, w)
            add("drop right operand", a, b, sp.src(n.left), .55 if isinstance(n.right, ast.Constant) else .4)
            add("drop left operand", a, b, sp.src(n.right), .3)
            if isinstance(n.op, (ast.Sub, ast.Div, ast.FloorDiv, ast.Mod)) or (isinstance(n.op, ast.Add)):
                add("swap operands", a, b, "%s %s %s" % (paren(n.right), tok, paren(n.left)),
                    .5 if not isinstance(n.op, ast.Add) else .3)
            if isinstance(n.op, ast.Sub):
                add("absolute difference", a, b, "abs(%s)" % sp.src(n), .5)
        elif isinstance(n, ast.BoolOp):
            tok, new = ("and", "or") if isinstance(n.op, ast.And) else ("or", "and")
            for x, y in zip(n.values, n.values[1:]):
                s = between(x, y, tok)
                if s:
                    add("boolean", s[0], s[1], new, .9 if len(n.values) == 2 else .5)
            a, b = sp.span(n)
            for i in range(len(n.values) - 1) if len(n.values) > 2 and new == "and" else ():     # "x or y or z" for "x or (y and z)"
                vs = [paren(v) if isinstance(v, ast.BoolOp) else sp.src(v) for v in n.values]
                add("regroup condition", a, b, " or ".join(vs[:i] + ["(%s and %s)" % (vs[i], vs[i + 1])] + vs[i + 2:]), .62)
            for i in range(len(n.values)):
                rest = [paren(v) if isinstance(v, ast.BoolOp) else sp.src(v) for k, v in enumerate(n.values) if k != i]
                add("drop condition", a, b, (" %s " % tok).join(rest), .6)
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.Not, ast.USub)):
            a, b = sp.span(n)
            add("remove '%s'" % ("not" if isinstance(n.op, ast.Not) else "-"), a, b, sp.src(n.operand),
                .9 if isinstance(n.op, ast.Not) else .5)
        elif isinstance(n, ast.Constant) and not isinstance(up, ast.Expr):
            a, b = sp.span(n)
            v = n.value
            if isinstance(v, bool):
                add("constant", a, b, str(not v), .9)
            elif isinstance(v, int):
                for new, w in [(v + 1, .8), (v - 1, .8), (0, .45), (1, .45), (2, .35)] + [(x, .3) for x in ints[:8]]:
                    add("constant", a, b, str(new) if new >= 0 else "(%d)" % new, w)
            elif isinstance(v, float):
                for x in (v + 1, v - 1, v * 10, v / 10):
                    add("constant", a, b, repr(x), .25)
            elif isinstance(v, str) and len(v) < 40:
                for x in [x for x in strs if x != v][:6] + ([" "] if v == "" else [""]):
                    add("string", a, b, repr(x), .3)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in names and not (
                isinstance(up, ast.Call) and up.func is n):
            a, b = sp.span(n)
            for x in [x for x in names if x != n.id][:9]:
                add("variable", a, b, x, .5)
            if isinstance(up, (ast.BinOp, ast.Compare, ast.Call, ast.Return, ast.Assign, ast.Subscript)):
                for x in reuse:                                    # the right expression is often written nearby
                    if n.id not in re.findall(r"\w+", x):
                        add("expression", a, b, x, .28)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and isinstance(up, (ast.Assign, ast.AugAssign)):
            a, b = sp.span(n)
            for x in [x for x in names if x != n.id][:9]:
                add("assigned variable", a, b, x, .45 if isinstance(up, ast.AugAssign) else .3)
        elif isinstance(n, ast.Attribute):
            a, b = sp.span(n)
            base = sp.span(n.value)[1]
            if isinstance(n.value, ast.Name) and n.value.id == "self" and not (isinstance(up, ast.Call) and up.func is n):
                for x in [x for x in self_attrs if x != n.attr][:8]:
                    add("attribute", base, b, "." + x, .45)
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], (ast.Subscript, ast.Attribute)):
            old, vals = sp.src(n.targets[0]), n.value.elts if isinstance(n.value, ast.Tuple) else [n.value]
            for i, v in enumerate(vals):                          # a running bound that is overwritten instead of extended
                if isinstance(v, ast.Name):
                    a, b = sp.span(v)
                    was = "%s[%d]" % (old, i) if isinstance(n.value, ast.Tuple) else old
                    for f in ("max", "min"):
                        add("keep the %s" % ("largest" if f == "max" else "smallest"), a, b, "%s(%s, %s)" % (f, was, v.id), .5)
        if isinstance(n, ast.Call):
            a, b = sp.span(n)
            f = n.func
            fname = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            fb = sp.span(f)[1]
            for fam in FAMILIES:
                if fname in fam:
                    for x in fam:
                        if x != fname:
                            add("function", fb - len(fname.encode()), fb, x, .8 if len(fam) == 2 else .55)
            if len(n.args) >= 2 and not any(isinstance(x, ast.Starred) for x in n.args):
                for i in range(len(n.args) - 1):
                    s0, s1 = sp.span(n.args[i]), sp.span(n.args[i + 1])
                    mid = sp.raw[s0[1]:s1[0]].decode()
                    add("swap arguments", s0[0], s1[1], sp.src(n.args[i + 1]) + mid + sp.src(n.args[i]), .6)
            if isinstance(f, ast.Attribute) and len(n.args) == 1 and not n.keywords and isinstance(f.value, ast.Name) and isinstance(
                    n.args[0], ast.Name) and f.value.id != "self":
                add("swap receiver and argument", a, b, "%s.%s(%s)" % (n.args[0].id, f.attr, f.value.id), .5)
            if isinstance(up, ast.Expr):
                add("return the result", a, b, "return " + sp.src(n), .3)
            if len(n.args) == 1 and not n.keywords and isinstance(f, ast.Name):
                add("unwrap call", a, b, sp.src(n.args[0]), .4)
            if isinstance(f, ast.Attribute) and not n.args and not isinstance(up, ast.Expr):
                add("drop method call", a, b, sp.src(f.value), .4)
            if fname in ("sorted", "sort") and not any(k.arg == "reverse" for k in n.keywords):
                add("reverse order", b - 1, b, (", " if n.args or n.keywords else "") + "reverse=True)", .4)
            if fname == "range" and n.args:
                last = n.args[min(1, len(n.args) - 1)]
                s0 = sp.span(last)
                add("range bound", s0[0], s0[1], sp.src(last) + " + 1", .65)
                add("range bound", s0[0], s0[1], sp.src(last) + " - 1", .5)
                if len(n.args) == 1:
                    add("range start", s0[0], s0[1], "1, " + sp.src(last), .45)
        if isinstance(n, ast.Subscript):
            s = n.slice
            if s.__class__.__name__ == "Index":            # Python 3.8 trees
                s = s.value
            if isinstance(s, ast.Slice):
                for x, nm in ((s.lower, "slice start"), (s.upper, "slice end")):
                    if x is not None:
                        q = sp.span(x)
                        add(nm, q[0], q[1], paren(x) + " + 1", .5)
                        add(nm, q[0], q[1], paren(x) + " - 1", .5)
                        add("drop " + nm, q[0], q[1], "", .3)
            elif not isinstance(s, (ast.Constant, ast.Tuple)):
                q = sp.span(s)
                add("index", q[0], q[1], sp.src(s) + " + 1", .35)
                add("index", q[0], q[1], sp.src(s) + " - 1", .35)
        if isinstance(n, ast.IfExp):
            q, r = sp.span(n.body), sp.span(n.orelse)
            a, b = sp.span(n)
            add("swap branches", a, b, "%s if %s else %s" % (sp.src(n.orelse), sp.src(n.test), sp.src(n.body)), .5)
        if isinstance(n, (ast.If, ast.While)):
            a, b = sp.span(n.test)
            add("negate condition", a, b, "not (%s)" % sp.src(n.test), .5)
        if isinstance(n, ast.AugAssign):
            s = between(n.target, n.value, BIN.get(type(n.op), ("+",))[0] + "=")
            if s and type(n.op) in BIN:
                for new, w in BIN[type(n.op)][1]:
                    add("operator", s[0], s[1], new + "=", w)
                add("assignment", s[0], s[1], "=", .35)
        if isinstance(n, (ast.Return, ast.Assign)) and n.value is not None and isinstance(
                n.value, (ast.Name, ast.BinOp, ast.Call, ast.Subscript, ast.Attribute)):
            a, b = sp.span(n.value)
            v = sp.src(n.value)
            add("off by one", a, b, v + " + 1", .35)
            add("off by one", a, b, v + " - 1", .35)
            if isinstance(n, ast.Return):
                for w in ("abs", "sorted", "set", "len", "list", "int", "round"):
                    add("wrap result", a, b, "%s(%s)" % (w, v), .2)
        if isinstance(n, ast.stmt):
            a, b = sp.span(n)
            if isinstance(n, (ast.Continue, ast.Break)):
                add("jump", a, b, "break" if isinstance(n, ast.Continue) else "continue", .55)
            if isinstance(n, (ast.Expr, ast.AugAssign, ast.Continue, ast.Break, ast.Assign)) and not (
                    isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
                add("remove statement", a, b, "pass", .35)
            if isinstance(n, ast.Return) and isinstance(up, (ast.For, ast.While)) and up.body[-1] is n and len(up.body) > 1:
                ind = " " * up.col_offset
                add("return after the loop", a, b, "pass\n%s%s" % (ind, sp.src(n)), .7)
            if isinstance(n, ast.If) and not n.orelse:
                add("remove branch", a, b, "pass", .4)
    seen: Set[str] = set()
    good = []
    for desc, new, w in out:
        if new in seen or new == text:
            continue
        seen.add(new)
        try:
            ast.parse(new)
        except (SyntaxError, ValueError):
            continue
        good.append(("line %d: %s" % (line, desc), new, w))
    return good


def rename_everywhere(repo, old: str, new: str, files: Iterable[str], attr_only: bool = False) -> Dict[str, str]:
    """Rename identifier tokens (never strings or comments) in the given files."""
    import io
    import tokenize
    out = {}
    for rel in files:
        text = repo.text_or_empty(rel)
        if old not in text:
            continue
        sp, hits = Spans(text), []
        try:
            prev = None
            for t in tokenize.generate_tokens(io.StringIO(text).readline):
                if t.type == tokenize.NAME and t.string == old and (not attr_only or (prev and prev.string in (".", "def"))):
                    hits.append(t.start)
                if t.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT):
                    prev = t
        except (tokenize.TokenError, SyntaxError, IndentationError):
            continue
        lines = text.split("\n")
        for row, col in reversed(hits):
            s = lines[row - 1]
            lines[row - 1] = s[:col] + new + s[col + len(old):]
        if hits:
            out[rel] = "\n".join(lines)
    return out


def near(name: str, pool: Iterable[str], top: int = 3) -> List[str]:
    """Names in ``pool`` plausibly meant by ``name``: small edit distance, or sharing most of their words."""
    words = lambda s: set(x.lower() for x in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+", s))
    scored = []
    for p in set(pool):
        if p == name:
            continue
        d = edit_distance(name.lower(), p.lower(), cap=4)
        a, b = words(name), words(p)
        j = len(a & b) / len(a | b) if a | b else 0
        if d <= (1 if len(name) <= 3 else 2) or name.lower().replace("_", "") == p.lower().replace("_", ""):
            scored.append((d, p))
        elif j >= .5 or (a and b and (a < b or b < a)):
            scored.append((5 - j, p))
    return [p for _, p in sorted(scored)[:top]]


class PythonAdapter(Adapter):
    name = "python"
    exts = (".py",)
    entry_rx = re.compile(r"__name__\s*==\s*['\"]__main__['\"]")

    # ---- understanding
    def unit(self, rel: str, text: str) -> Unit:
        u = Unit(rel, self.name, "ast", lines=text.count("\n") + 1)
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError) as e:
            u.method = "none"
            u.error = {"msg": getattr(e, "msg", str(e)), "line": getattr(e, "lineno", 1) or 1}
            return u
        _Units(u).visit(tree)
        return u

    @staticmethod
    def _bases(repo, rel: str) -> List[str]:
        out = [""] + (["src/"] if any(f.startswith("src/") for f in repo.files) else [])
        d = os.path.dirname(rel)
        while d:                                          # the import root of the importing file's package
            if d + "/__init__.py" not in repo.units:
                out.append(d + "/")
                break
            d = os.path.dirname(d)
        return list(dict.fromkeys(out))

    def _module(self, repo, rel: str, module: str, level: int) -> Optional[str]:
        path = module.replace(".", "/")
        if level:
            d = rel
            for _ in range(level):
                d = os.path.dirname(d)
            bases = [d + "/" if d else ""]
        else:
            bases = self._bases(repo, rel)
        for b in bases:
            for c in ((b + path + ".py", b + path + "/__init__.py") if path else (b + "__init__.py",)):
                if c in repo.units:
                    return c
        return None

    def resolve(self, repo, rel: str, imp) -> List[str]:
        out = []
        m = self._module(repo, rel, imp.module, imp.level)
        if m:
            out.append(m)
        for n, _ in imp.names:
            s = self._module(repo, rel, (imp.module + "." if imp.module else "") + n, imp.level)
            if s:
                out.append(s)
        return out

    def external(self, repo, rel: str, imp) -> Optional[str]:
        top = imp.module.split(".")[0]
        if imp.level or not top or top in mcode.STDLIB or self.resolve(repo, rel, imp):
            return None
        return None if any(f == top + ".py" or ("/" + f).find("/%s/" % top) >= 0 for f in repo.units) else top

    # ---- testing
    _servers: Dict[str, Server] = {}

    def prepare(self, repo, root: str) -> None:
        """Speed up the many short runs of a search."""
        if os.name == "nt" or root in self._servers or not self.has_tests(repo):
            return
        tops = {re.sub(r"\.py$", "", f[4:] if f.startswith("src/") else f).split("/")[0] for f in repo.units}
        if not tops & PRELOADED:
            try:
                self._servers[root] = Server(mcode.python_for(root), root, self._framework(repo))
            except OSError:
                pass

    def release(self, root: str) -> None:
        s = self._servers.pop(root, None)
        if s:
            s.close()

    def _tests(self, repo) -> List[str]:
        return [f for f in repo.files if re.search(r"(^|/)(test_[^/]*|[^/]*_test|tests?)\.py$", f)]

    def has_tests(self, repo) -> bool:
        return bool(self._tests(repo))

    def _framework(self, repo) -> str:
        info = mcode.detect_tests(repo.root, repo.files, [])
        found = info["framework"] if info and info["framework"] in ("pytest", "unittest") else "unittest"
        if found == "unittest" and any(re.search(rx, repo.text_or_empty(f)) for f, rx in (
                ("pyproject.toml", r"(?m)^\[tool\.pytest"), ("setup.cfg", r"(?m)^\[tool:pytest\]"), ("tox.ini", r"(?m)^\[pytest\]|^\s+(?:python -m )?pytest\b"),
                ("pytest.ini", r""), ("requirements-dev.txt", r"(?m)^pytest\b"))
                if os.path.isfile(os.path.join(repo.root, f))):
            return "pytest if installed"                       # unittest would silently miss tests written for pytest
        return found

    def _exec(self, repo, root: str, only, timeout: float, cover: bool = False, each: float = 0) -> Dict[str, Any]:
        srv = self._servers.get(root)
        if srv is not None and srv.ok and srv.sandbox is not None:
            tmp = tempfile.mkdtemp(prefix="run-", dir=srv.tmp)         # the one helper folder its sandbox can see
        else:
            tmp = confined.mkdtemp("kinora-pyrun-")
        try:
            script, out = os.path.join(tmp, "run_tests.py"), os.path.join(tmp, "out.json")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(RUNNER)
            groups: Dict[Tuple[str, str], List[str]] = {}
            for f in self._tests(repo):
                d = top = os.path.dirname(f)
                while top and os.path.exists(os.path.join(root, top, "__init__.py")):
                    top = os.path.dirname(top)
                groups.setdefault((os.path.join(root, d), os.path.join(root, top)), []).append(os.path.basename(f))
            path = [root] + ([os.path.join(root, "src")] if os.path.isdir(os.path.join(root, "src")) else [])
            cfg = {"root": root, "out": out, "mode": self._framework(repo), "only": sorted(only) if only else None,
                   "path": path, "cover": cover, "each": each or min(30, timeout),  # seconds a single test may take
                   "discover": [(s, t, n) for (s, t), n in sorted(groups.items())]}
            if len(json.dumps(cfg)) > 100000:
                cfg["only"] = None
            if srv is not None and srv.ok:
                r = srv.ask(cfg, timeout)
            else:
                r = mcode.run_limited([mcode.python_for(root), script, json.dumps(cfg)], root, timeout,
                                      env={"PYTHONPATH": os.pathsep.join(path)})
            try:
                with confined.open_result(out) as fh:
                    d = json.load(fh)
                    return dict(d, rc=r["rc"], duration=r["duration_s"], tail=(r["out"] + r["err"])[-3000:], framework=d["mode"])
            except (OSError, ValueError):
                return {"error": "tests timed out" if r.get("timeout") else "the test process died: %s" % (
                    r["err"][-400:] or "exit %s" % r["rc"]), "tail": (r["out"] + r["err"])[-3000:],
                    "duration": r["duration_s"], "framework": cfg["mode"]}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def run(self, repo, root: str, only=None, timeout: float = 300, each: float = 0) -> Run:
        d = self._exec(repo, root, only, timeout, each=each)
        run = Run(d.get("tests", {}), error=d.get("error"), duration_s=d.get("duration", 0), tail=d.get("tail", ""),
                  frameworks=[d["framework"]])
        for tid, f in sorted(d.get("fails", {}).items()):
            run.failures.append(self._failure(repo, tid, f))
        return run

    def _failure(self, repo, tid: str, f: Dict[str, Any]) -> Failure:
        typ, msg, frames = f["type"], f["msg"], f["frames"]
        if "Traceback (most recent call last)" in msg:                 # unittest wraps import errors in text
            inner = mcode.parse_python_failures(msg, repo.root)
            if inner and inner[-1].get("exception"):
                frames = inner[-1]["frames"]
                typ, msg = inner[-1]["exception"]["type"], inner[-1]["exception"]["msg"]
                m = re.findall(r'File "([^"]+)", line (\d+)\n', f["msg"])
                if typ in ("SyntaxError", "IndentationError", "TabError") and m:
                    p = os.path.relpath(m[-1][0], repo.root).replace(os.sep, "/")
                    frames = frames + [{"file": p, "line": int(m[-1][1]), "func": "<syntax>"}]
        fl = Failure(tid, "test", self.name, typ, msg, frames=frames)
        fl.test_file = next((x["file"] for x in frames if is_test(x["file"])), tid.split("::")[0] if "::" in tid else "")
        m = re.match(r"(.+?) != (.+?)(?: : .*)?(?:\n|$)", msg) if typ == "AssertionError" else None
        if m:                                                          # unittest: first != second
            fl.actual, fl.expected = m.group(1), m.group(2)
        else:
            m = re.match(r"assert (.+?) == (.+?)(?:\n|$)", msg)
            if m:
                fl.actual, fl.expected = m.group(1), m.group(2)
        return fl

    def checks(self, repo, root: str, timeout: float = 300) -> Run:
        run = Run()
        for p, u in sorted(repo.units.items()):
            if u.language == self.name and u.error and not is_test(p):
                run.failures.append(Failure("build:%s" % p, "build", self.name, "SyntaxError", u.error["msg"], p,
                                            u.error["line"]))
        return run

    def coverage(self, repo, root: str, run: Run, timeout: float = 120):
        if len(run.tests) > 1500:
            return {}
        d = self._exec(repo, root, None, timeout, cover=True, each=3 if any(f.type == "TestTimeout" for f in run.failures) else 0)
        return {t: {(f, l) for f, l in ls} for t, ls in d.get("cov", {}).items()}

    # ---- repairing: edits the error message itself points to
    def _editable(self, repo) -> List[str]:
        return [p for p, u in repo.units.items() if u.language == self.name and not protected(p)]

    def _dotted(self, repo, target: str, importer: str) -> str:
        base = max((b for b in self._bases(repo, importer) if target.startswith(b)), key=len, default="")
        return re.sub(r"(/__init__)?\.py$", "", target[len(base):]).replace("/", ".")

    def evidence(self, repo, failure: Failure) -> List[Edit]:
        t, msg = failure.type, failure.msg
        out: List[Edit] = []
        ok = lambda f: not protected(f) and f in repo.units
        frames = [f for f in failure.frames if ok(f["file"])]
        top = frames[-1] if frames and failure.frames and frames[-1] is failure.frames[-1] else None
        if failure.kind == "build":
            top = {"file": failure.file, "line": failure.line}

        def add(desc, changes, w, kind="evidence", where=None):
            changes = {k: v for k, v in changes.items() if v != repo.text_or_empty(k)}
            if changes and all(ok(k) for k in changes):
                out.append(Edit(desc, changes, kind, w, where or ((top["file"], top["line"]) if top else ("", 0))))
        if t in ("SyntaxError", "IndentationError", "TabError") and top:
            for d, new in mcode.fix_syntax(repo.text(top["file"]), {"line": top["line"]}):
                add(d, {top["file"]: new}, 1.0)
        elif t in ("NameError", "UnboundLocalError") and top:
            m = re.search(r"name '(\w+)' is not defined", msg)
            if m:
                self._name(repo, m.group(1), top, add)
        elif t in ("ImportError", "ModuleNotFoundError"):
            self._import(repo, msg, failure, add)
        elif t == "AttributeError":
            self._attribute(repo, msg, failure, top, add)
        elif t == "TypeError":
            m = re.search(r"unsupported operand type\(s\) for (\S+?)=?: '(\w+)' and '(\w+)'", msg)
            new = {"str": "+", "tuple": "+", "list": "+", "set": "|", "dict": "|"}.get(m.group(2)) if m and m.group(2) == m.group(3) else None
            if new and top:                                    # these types support exactly one combining operator
                ls = repo.text(top["file"]).split("\n")
                for x in re.finditer(re.escape(m.group(1)), ls[top["line"] - 1]):
                    s = ls[top["line"] - 1]
                    add("combine two %ss with %s" % (m.group(2), new), {top["file"]: "\n".join(
                        ls[:top["line"] - 1] + [s[:x.start()] + new + s[x.end():]] + ls[top["line"]:])}, .85)
            self._type(repo, msg, failure, top, add)
        elif t == "KeyError" and frames:
            self._key(repo, msg, frames[-1], add)
            self._unregistered(repo, msg.strip().strip("'\""), frames[-1], add)
        if t in ("ZeroDivisionError", "IndexError", "ValueError", "TypeError", "KeyError") and top:
            self._guard(repo, top, add, failure)
        if failure.expected and failure.actual:
            self._literal(repo, failure, add)
        return out

    def _name(self, repo, name, top, add):
        f, text = top["file"], repo.text(top["file"])
        for d, new in mcode.fix_name_error(text, name, top["line"]):
            add(d, {f: new}, .95 if d.startswith("add") else .9)
        for p, s in repo.definitions(name, self.name)[:4]:
            if p != f and s.parent is None:
                add("import %s from %s" % (name, p), {f: mcode._add_import(text, "from %s import %s" % (
                    self._dotted(repo, p, f), name))}, .97)
        imported = {l: (p, s) for p in repo.deps.get(f, []) for s in repo.units[p].symbols for l in [s.name]
                    if s.parent is None}
        for n in near(name, imported):
            new = mcode._replace_name(text, top["line"], name, n)
            if new:
                add("use %s instead of %s" % (n, name), {f: new}, .8)
        ls = text.split("\n")
        if re.search(r"\bself\.%s\b" % re.escape(name), text) and top["line"] <= len(ls):
            ls[top["line"] - 1] = re.sub(r"(?<![\w.])%s\b" % re.escape(name), "self." + name, ls[top["line"] - 1])
            add("use self.%s" % name, {f: "\n".join(ls)}, .9)

    def _import(self, repo, msg, failure, add):
        m = re.search(r"cannot import name '(\w+)' from (?:partially initialized module )?'([\w.]+)'", msg)
        if m:
            name, mod = m.groups()
            src = next((p for p in repo.units if re.sub(r"(/__init__)?\.py$", "", p).replace("/", ".") in (
                mod, "src." + mod)), None) or next((p for p in repo.units if self._dotted(repo, p, p) == mod), None)
            users = [p for p, u in repo.units.items() if u.language == self.name for im in u.imports
                     if any(n == name for n, _ in im.names) and (src is None or src in self.resolve(repo, p, im))]
            edit = [p for p in users if not protected(p)]
            fixed_side = any(protected(p) for p in users)             # a test imports the old name
            if (mod, name) in MOVED:
                nm, nn = MOVED[(mod, name)]
                self._retarget(repo, edit, name, mod, nm, nn, add, .98)
            for p, s in repo.definitions(name, self.name)[:3]:
                if p != src and s.parent is None:
                    if edit:
                        self._retarget(repo, edit, name, mod, None, name, add, .97, target=p)
                    if src and not protected(src) and self._dotted(repo, p, src) != mod:
                        add("re-export %s from %s" % (name, src), {src: mcode._add_import(repo.text(src), (
                            "from %s import %s" % (self._dotted(repo, p, src), name)))}, .9 if fixed_side else .5)
            if src:
                for n in near(name, [s.name for s in repo.units[src].symbols if s.parent is None]):
                    if edit:
                        add("use the current name %s for %s in %d file(s)" % (n, name, len(edit)),
                            rename_everywhere(repo, name, n, edit), .6 if fixed_side else .95)
                    everyone = [p for p in self._editable(repo)]
                    add("restore the name %s (now %s)" % (name, n), rename_everywhere(repo, n, name, everyone),
                        .96 if fixed_side else .55)
            return
        m = re.search(r"No module named '([\w.]+)'", msg)
        if not m:
            return
        mod = m.group(1)
        mods = {self._dotted(repo, p, p): p for p in self._editable(repo)}
        users = [p for p, u in repo.units.items() if not protected(p) and any(
            im.level == 0 and (im.module == mod or im.module.startswith(mod + ".")) for im in u.imports)]
        base = mod.split(".")[-1]
        cands = [x for x in mods if x.split(".")[-1] == base] + near(mod, mods) + \
            [x for x in mods if x.split(".")[-1] in near(base, [y.split(".")[-1] for y in mods])]
        for c in list(dict.fromkeys(cands))[:4]:
            ch = {}
            for u in users:
                ch[u] = self._other_module(repo.text(u), mod, c)
            add("import %s instead of %s in %d file(s)" % (c, mod, len(users)), ch, .9)
        if not cands and users and mod not in repo.documentation():      # a misspelled standard module, unless it names a package
            for c in near(mod, sorted(sys.stdlib_module_names))[:2]:
                add("import the standard module %s instead of %s" % (c, mod), {u: self._other_module(repo.text(u), mod, c) for u in users}, .9)

    @staticmethod
    def _other_module(text: str, old: str, new: str) -> str:
        """Import ``new`` for ``old``; where the module itself was the name in use, the uses follow."""
        plain = re.search(r"(?m)^\s*import\s+(?:[\w.]+\s*,\s*)*%s\s*(?:,|#|$)" % re.escape(old), text)
        text = re.sub(r"(?m)^(\s*(?:from|import)\s+(?:[\w.]+\s*,\s*)*)%s(?=[\s.,]|$)" % re.escape(old), r"\g<1>" + new, text)
        return re.sub(r"(?<![\w.'\"])%s(?=\.\w)" % re.escape(old), new, text) if plain else text

    def _retarget(self, repo, users, name, mod, new_mod, new_name, add, w, target=None):
        """Import ``name`` from another module in every file that asks the old one for it."""
        ch = {}
        for u in users:
            text = repo.text(u)
            sp, tree = Spans(text), ast.parse(text)
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom) and any(a.name == name for a in n.names):
                    dest = new_mod or self._dotted(repo, target, u)
                    keep = [a.name + (" as " + a.asname if a.asname else "") for a in n.names if a.name != name]
                    al = next(a for a in n.names if a.name == name)
                    local = al.asname or name
                    line = "from %s import %s%s" % (dest, new_name, " as " + local if local != new_name else "")
                    a, b = sp.span(n)
                    if keep:
                        line = "from %s import %s\n%s%s" % ("." * n.level + (n.module or ""), ", ".join(keep),
                                                            " " * n.col_offset, line)
                    ch[u] = sp.put(a, b, line)
                    break
        add("import %s from %s in %d file(s)" % (new_name, new_mod or target, len(ch)), ch, w)

    def _members(self, repo, cls: str) -> Tuple[Set[str], List[str]]:
        """Attributes and methods of a project class (through project base classes) and the files defining it."""
        names, files, todo, seen = set(), [], [cls], set()
        while todo:
            c = todo.pop()
            if c in seen:
                continue
            seen.add(c)
            for p, s in repo.definitions(c, self.name):
                if s.kind != "class":
                    continue
                files.append(p)
                for n in ast.walk(ast.parse(repo.text(p))):
                    if isinstance(n, ast.ClassDef) and n.name == c:
                        todo += [b.id for b in n.bases if isinstance(b, ast.Name)]
                        for x in ast.walk(n):
                            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                names.add(x.name)
                            elif isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == "self" \
                                    and isinstance(x.ctx, ast.Store):
                                names.add(x.attr)
                            elif isinstance(x, ast.AnnAssign) and isinstance(x.target, ast.Name):
                                names.add(x.target.id)
        return {n for n in names if not n.startswith("__")}, files

    def _attribute(self, repo, msg, failure, top, add):
        last = failure.frames[-1] if failure.frames else None
        m = re.search(r"module '([\w.]+)' has no attribute '(\w+)'", msg)
        if m:
            mod, name = m.groups()
            if (mod, name) in MOVED and top:
                nm, nn = MOVED[(mod, name)]
                f = top["file"]
                new = re.sub(r"\b%s\.%s\b" % (re.escape(mod), name), nm + "." + nn, repo.text(f))
                add("use %s.%s" % (nm, nn), {f: new if nm == mod else mcode._add_import(new, "import " + nm)}, .98)
            src = next((p for p in repo.units if self._dotted(repo, p, p) == mod), None)
            if src:
                pool = [s.name for s in repo.units[src].symbols if s.parent is None]
                users = [p for p in self._editable(repo) if src in repo.deps.get(p, [])]
                for n in near(name, pool):
                    add("use the current name %s for %s" % (n, name), rename_everywhere(repo, name, n, users, True), .92)
                    add("restore the name %s (now %s)" % (name, n), rename_everywhere(repo, n, name, self._editable(repo)),
                        .96 if last and is_test(last["file"]) else .5)
                for p, s in repo.definitions(name, self.name)[:2]:
                    if p != src and s.parent is None and not protected(src):
                        add("re-export %s from %s" % (name, src), {src: mcode._add_import(repo.text(src), (
                            "from %s import %s" % (self._dotted(repo, p, src), name)))}, .7)
            return
        m = re.search(r"'(\w+)' object has no attribute '(\w+)'", msg)
        if not m:
            m = re.search(r"type object '(\w+)' has no attribute '(\w+)'", msg)
        if not m:
            return
        cls, name = m.groups()
        if cls == "NoneType":
            if last:
                self._returns(repo, last, add)
            return
        if cls in mcode.BUILTIN_TYPES:
            if top:
                for n in near(name, [x for x in dir(mcode.BUILTIN_TYPES[cls]) if x[0] != "_"]):
                    ls = repo.text(top["file"]).split("\n")
                    ls[top["line"] - 1] = re.sub(r"\.%s\b" % name, "." + n, ls[top["line"] - 1])
                    add("use %s.%s instead of %s" % (cls, n, name), {top["file"]: "\n".join(ls)}, .95)
            return
        members, files = self._members(repo, cls)
        users = self._editable(repo)
        if not near(name, members) and files and top:
            called = {n for p, u in repo.units.items() for n, _ in u.calls} | {
                m for p in repo.units if p not in files for m in re.findall(r"\.(\w+)\b", repo.text_or_empty(p))}
            methods = {s.name for p in files for s in repo.units[p].symbols if s.parent == cls and s.kind == "method" and s.name[0] != "_"}
            idle = sorted(methods - called)
            if len(idle) == 1:                                 # one method nobody calls, one call without a method
                add("use %s.%s instead of %s everywhere" % (cls, idle[0], name), rename_everywhere(repo, name, idle[0], users, True), .8)
        from_test = bool(last and is_test(last["file"]))
        for n in near(name, members):
            if top:
                ls = repo.text(top["file"]).split("\n")
                ls[top["line"] - 1] = re.sub(r"\.%s\b" % name, "." + n, ls[top["line"] - 1])
                add("use %s.%s instead of %s" % (cls, n, name), {top["file"]: "\n".join(ls)}, .9)
                add("use %s.%s instead of %s everywhere" % (cls, n, name), rename_everywhere(repo, name, n, users, True), .88)
            add("restore the member %s.%s (now %s)" % (cls, name, n), rename_everywhere(repo, n, name, users, True),
                .95 if from_test else .5)

    def _returns(self, repo, frame, add):
        """A call produced None: a project function called there may have lost its ``return``."""
        u = repo.units.get(frame["file"])
        names = [n for n, l in (u.calls if u else []) if l == frame["line"]]
        # the value may have been stored on an earlier line of the same function
        enc = u.enclosing(frame["line"]) if u else None
        if enc:
            names += [n for n, l in u.calls if enc.line <= l < frame["line"]]
        for name in dict.fromkeys(names):
            for p, s in repo.definitions(name, self.name)[:3]:
                if protected(p) or s.kind == "class":
                    continue
                text = repo.text(p)
                fn = next((n for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and n.lineno == s.line or getattr(n, "name", None) == name and getattr(n, "end_lineno", 0) == s.end), None)
                if fn is None or any(isinstance(x, ast.Return) and x.value is not None for x in ast.walk(fn)):
                    continue
                last, sp = fn.body[-1], Spans(text)
                a, b = sp.span(last)
                if isinstance(last, ast.Expr):
                    add("return the value of %s" % name, {p: sp.put(a, a, "return ")}, .96, where=(p, last.lineno))
                for v in reversed(local_names(fn)):
                    add("return %s from %s" % (v, name), {p: sp.put(b, b, "\n%sreturn %s" % (" " * last.col_offset, v))},
                        .85, where=(p, last.lineno))

    def _type(self, repo, msg, failure, top, add):
        if "NoneType" in msg and failure.frames:
            self._returns(repo, failure.frames[-1], add)
        m = re.search(r"(?:(\w+)\.)?(\w+)\(\) got an unexpected keyword argument '(\w+)'", msg)
        if m:
            fn, kw = m.group(2), m.group(3)
            defs = repo.definitions(m.group(1), self.name) if fn == "__init__" and m.group(1) else []
            targets = [(p, s) for p, s in repo.definitions(fn, self.name) if fn != "__init__" or s.parent == m.group(1)]
            callee = m.group(1) if defs else fn
            tests_use = any(is_test(p) for p, _ in repo.callers(callee) if re.search(r"\b%s\s*=" % kw, repo.text_or_empty(p)))
            for p, s in targets[:3]:
                for n in near(kw, [x for x in s.params if x[0] != "*"]) or [
                        x for x in s.params if x[0] != "*" and x not in ("self", "cls")][:3]:
                    ch = {}
                    for q in self._editable(repo):
                        new = self._kwarg(repo.text(q), callee, kw, n)
                        if new:
                            ch[q] = new
                    add("pass %s= instead of %s= to %s in %d file(s)" % (n, kw, callee, len(ch)), ch, .6 if tests_use else .95)
                    if not protected(p):
                        add("rename parameter %s of %s to %s" % (n, callee, kw), self._param(repo, p, s, n, kw),
                            .95 if tests_use else .5, where=(p, s.line))
            return
        m = re.search(r"(?:(\w+)\.)?(\w+)\(\) missing \d+ required (?:positional|keyword-only) arguments?: (.+)", msg)
        if m:
            fn, missing = m.group(2), re.findall(r"'(\w+)'", m.group(3))
            callee = m.group(1) if fn == "__init__" and m.group(1) else fn
            ch: Dict[str, str] = {}
            for q in self._editable(repo):
                new = self._pass_missing(repo, q, callee, missing)
                if new:
                    ch[q] = new
            add("pass %s to %s in %d file(s)" % (", ".join(missing), callee, len(ch)), ch, .92)
            for p, s in repo.definitions(fn, self.name)[:2]:
                if not protected(p) and len(missing) == 1:
                    for v, w in (("None", .5), ("0", .35), ("1", .3), ("''", .25), ("False", .3), ("True", .25)):
                        new = re.sub(r"(def\s+%s\s*\([^)]*?\b%s(?:\s*:\s*[\w\[\]., ]+?)?)(?=\s*[,)])" % (fn, missing[0]),
                                     lambda k: k.group(1) + "=" + v, repo.text(p), count=1)
                        add("default %s=%s in %s" % (missing[0], v, fn), {p: new}, w, where=(p, s.line))
            return
        m = re.search(r"(\w+)\(\) takes (?:from \d+ to )?(\d+) positional arguments? but (\d+) (?:was|were) given", msg)
        if m:
            fn, want, got = m.group(1), int(m.group(2)), int(m.group(3))
            for p, s in repo.definitions(fn, self.name)[:3]:
                if protected(p):
                    continue
                if s.kind == "method" and "self" not in s.params and got == want + 1:
                    new = re.sub(r"(def\s+%s\s*\()\s*(\)?)" % fn, lambda k: k.group(1) + ("self)" if k.group(2) else "self, "),
                                 repo.text(p), count=1)
                    add("add self to %s" % fn, {p: new}, .97, where=(p, s.line))
            ch = {}
            for q in self._editable(repo):
                new = self._drop_extra(repo.text(q), fn, want, got)
                if new:
                    ch[q] = new
            add("drop the extra argument of %s in %d file(s)" % (fn, len(ch)), ch, .75)
        if top and re.search(r"unsupported operand|can only concatenate|must be str|not supported between", msg):
            text, sp = repo.text(top["file"]), Spans(repo.text(top["file"]))
            for n in ast.walk(ast.parse(text)):
                if isinstance(n, (ast.BinOp, ast.Compare)) and n.lineno == top["line"]:
                    sides = [n.left] + ([n.right] if isinstance(n, ast.BinOp) else n.comparators)
                    for x in sides:
                        a, b = sp.span(x)
                        for conv in ("str", "int", "float", "list"):
                            if conv in msg or conv == "float":
                                add("convert with %s()" % conv, {top["file"]: sp.put(a, b, "%s(%s)" % (conv, sp.src(x)))}, .7)

    @staticmethod
    def _calls(text: str, callee: str):
        for n in ast.walk(ast.parse(text)):
            if isinstance(n, ast.Call) and (getattr(n.func, "id", None) == callee or getattr(n.func, "attr", None) == callee):
                yield n

    def _kwarg(self, text, callee, old, new) -> Optional[str]:
        sp, spots = Spans(text), []
        for n in self._calls(text, callee):
            if any(k.arg == new for k in n.keywords):
                continue
            for k in n.keywords:
                if k.arg == old:
                    a = sp.span(k.value)[0]
                    j = sp.raw.rfind(old.encode(), 0, a)
                    spots.append(j)
        for j in sorted(spots, reverse=True):
            sp.raw = sp.raw[:j] + new.encode() + sp.raw[j + len(old.encode()):]
        return sp.raw.decode() if spots else None

    def _param(self, repo, rel, sym, old, new) -> Dict[str, str]:
        """Rename a parameter inside its function, and as a keyword at the project's call sites."""
        text = repo.text(rel)
        sp = Spans(text)
        tree = ast.parse(text)
        fn = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and n.name == sym.name and n.end_lineno == sym.end), None)
        if fn is None:
            return {}
        spots = {sp.at(n.lineno, n.col_offset) for n in ast.walk(fn) if (isinstance(n, ast.arg) and n.arg == old) or
                 (isinstance(n, ast.Name) and n.id == old)}
        for j in sorted(spots, reverse=True):
            sp.raw = sp.raw[:j] + new.encode() + sp.raw[j + len(old.encode()):]
        out = {rel: sp.raw.decode()}
        callee = sym.parent if sym.name == "__init__" else sym.name
        for q in self._editable(repo):
            t = self._kwarg(out.get(q) or repo.text(q), callee, old, new)
            if t:
                out[q] = t
        return out

    def _pass_missing(self, repo, rel, callee, missing) -> Optional[str]:
        """Add the missing arguments at the project's call sites, from names available there."""
        text = repo.text(rel)
        tree, sp = ast.parse(text), Spans(text)
        spots = []
        for n in self._calls(text, callee):
            have = {k.arg for k in n.keywords}
            if have & set(missing) or None in have:
                continue
            fn = None
            for f in ast.walk(tree):
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.lineno <= n.lineno <= f.end_lineno:
                    fn = f if fn is None or f.lineno > fn.lineno else fn
            scope = set(local_names(fn)) | {s.name for s in repo.units[rel].symbols if s.parent is None}
            attrs = {a.attr for a in ast.walk(tree) if isinstance(a, ast.Attribute) and isinstance(a.value, ast.Name)
                     and a.value.id == "self" and isinstance(a.ctx, ast.Store)}
            in_method = fn is not None and any(a.arg == "self" for a in fn.args.args)
            vals = []
            for m in missing:
                pick = m if m in scope else next(iter(near(m, scope, 1)), None)
                if m in attrs and in_method and m not in scope:
                    pick = "self." + m
                if pick is None:
                    return None
                vals.append("%s=%s" % (m, pick))
            end = sp.span(n)[1] - 1
            body = sp.raw[sp.span(n.func)[1]:end].decode().strip("( \n")
            spots.append((end, ("" if not body else ", ") + ", ".join(vals)))
        for j, ins in sorted(spots, reverse=True):
            sp.raw = sp.raw[:j] + ins.encode() + sp.raw[j:]
        return sp.raw.decode() if spots else None

    def _drop_extra(self, text, callee, want, got) -> Optional[str]:
        sp, spots = Spans(text), []
        for n in self._calls(text, callee):
            extra = got - want
            if 0 < extra < len(n.args) + 1 and len(n.args) in (got, got - 1):
                keep = n.args[:len(n.args) - extra]
                a = sp.span(keep[-1])[1] if keep else sp.span(n.args[0])[0]
                spots.append((a, sp.span(n.args[-1])[1]))
        for a, b in sorted(spots, reverse=True):
            sp.raw = sp.raw[:a] + sp.raw[b:]
        return sp.raw.decode() if spots else None

    def _key(self, repo, msg, frame, add):
        """Producer and consumer of a dictionary disagree about a key."""
        key = msg.strip().strip("'\"")
        if not key or len(key) > 60:
            return
        keys: Dict[str, Set[str]] = {}
        for p in self._editable(repo):
            for n in ast.walk(ast.parse(repo.text(p))) if not repo.units[p].error else ():
                cs = []
                if isinstance(n, ast.Dict):
                    cs = n.keys
                elif isinstance(n, ast.Subscript):
                    cs = [n.slice]
                elif isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("get", "pop", "setdefault") and n.args:
                    cs = [n.args[0]]
                for c in cs:
                    if isinstance(c, ast.Constant) and isinstance(c.value, str):
                        keys.setdefault(c.value, set()).add(p)

        def swap(old, new, files):
            ch = {}
            for p in files:
                ch[p] = re.sub(r"(['\"])%s\1" % re.escape(old), lambda m: m.group(1) + new + m.group(1), repo.text(p))
            return ch
        for n in near(key, keys):
            users = keys.get(key, set())
            add("read key %r instead of %r in %d file(s)" % (n, key, len(users)), swap(key, n, users), .93)
            add("write key %r instead of %r" % (key, n), swap(n, key, keys[n]), .9)

    def _unregistered(self, repo, key, frame, add):
        """A handler registers itself under this key when its module is imported, and nothing imports the module."""
        used = {d for p, ds in repo.deps.items() if not is_test(p) for d in ds}
        for p in self._editable(repo):
            if p in used or p.endswith("__init__.py") or repo.units[p].error or key not in repo.text(p) or p == frame["file"]:
                continue
            hit = any(isinstance(c, ast.Call) and any(isinstance(a, ast.Constant) and a.value == key for a in c.args)
                      for n in ast.parse(repo.text(p)).body for c in (getattr(n, "decorator_list", None) or [getattr(n, "value", None)]))
            if not hit:
                continue
            home = p.rsplit("/", 1)[0] + "/__init__.py" if "/" in p else ""
            mod = p.rsplit("/", 1)[-1][:-3]
            others = [q for q in self._editable(repo) if q.rsplit("/", 1)[0] == p.rsplit("/", 1)[0] and q not in used | {p, home}
                      and any(getattr(n, "decorator_list", None) for n in ast.parse(repo.text(q)).body)] if home else []
            if home in repo.units and re.search(r"(?m)^(from|import) ", repo.text(home)):
                names = ", ".join(sorted([mod] + [q.rsplit("/", 1)[-1][:-3] for q in others]))
                add("import %s in %s" % (names, home), {home: repo.text(home).rstrip("\n") + "\nfrom . import %s\n" % names}, .93, where=(home, 1))
            else:
                add("import %s in %s" % (mod, frame["file"]), {frame["file"]: mcode._add_import(
                    repo.text(frame["file"]), "import " + self._dotted(repo, p, frame["file"]))}, .85)

    def _guard(self, repo, top, add, failure):
        """A crash on empty input: return an empty result early (the value is confirmed by the tests)."""
        text = repo.text(top["file"])
        fn = None
        for n in ast.walk(ast.parse(text)):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= top["line"] <= n.end_lineno:
                fn = n if fn is None or n.lineno > fn.lineno else fn
        if fn is None:
            return
        first = fn.body[1] if len(fn.body) > 1 and isinstance(fn.body[0], ast.Expr) and isinstance(
            getattr(fn.body[0], "value", None), ast.Constant) else fn.body[0]
        params = [a.arg for a in fn.args.args if a.arg not in ("self", "cls")][:3]
        ls, ind = text.split("\n"), " " * first.col_offset
        for p in params:
            for v, w in (("0", .5), ("None", .5), ("[]", .4), ("0.0", .3), ("''", .3), ("False", .25), ("True", .2)):
                add("return %s when %s is empty" % (v, p), {top["file"]: "\n".join(
                    ls[:first.lineno - 1] + ["%sif not %s:" % (ind, p), "%s    return %s" % (ind, v)] +
                    ls[first.lineno - 1:])}, w, where=(top["file"], first.lineno))

    def _literal(self, repo, failure, add):
        """The result differs from the expected value in one literal that the source spells out."""
        try:
            act, exp = ast.literal_eval(failure.actual), ast.literal_eval(failure.expected)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            return
        pairs = []
        if type(act) is type(exp) and isinstance(act, (list, tuple)) and len(act) == len(exp):
            diff = [(a, e) for a, e in zip(act, exp) if a != e]
            pairs = diff[:1] if len(diff) == 1 else []
        elif isinstance(act, dict) and isinstance(exp, dict):
            pairs = [(act[k], exp[k]) for k in act if k in exp and act[k] != exp[k]][:2]
            gone, new = [k for k in act if k not in exp], [k for k in exp if k not in act]
            if len(gone) == len(new) == 1:
                pairs.append((gone[0], new[0]))
        else:
            pairs = [(act, exp)]
        for a, e in pairs:
            if not isinstance(a, str) or not isinstance(e, str) or not a:
                continue
            sm = re.findall(r"\w+|\W+", a), re.findall(r"\w+|\W+", e)
            d = [(x, y) for x, y in zip(*sm) if x != y] if len(sm[0]) == len(sm[1]) else []
            for old, new in [(a, e)] + ([d[0]] if len(d) == 1 else []):
                for p in self._editable(repo):
                    text = repo.text(p)
                    sp = Spans(text)
                    for n in ast.walk(ast.parse(text)) if not repo.units[p].error else ():
                        if isinstance(n, ast.Constant) and isinstance(n.value, str) and old in n.value and len(old) > 1:
                            x, y = sp.span(n)
                            src = sp.raw[x:y].decode()
                            if src.count(old) == 1:
                                add("text %r -> %r" % (old[:40], new[:40]), {p: sp.put(x, y, src.replace(old, new))}, .85,
                                    "expected-value", (p, n.lineno))

    def mechanisms(self, repo, rel: str, lines, failures) -> List[Edit]:
        from .mechanisms import fixes
        return [Edit(f.desc, {rel: t}, "mechanism", f.weight, (rel, f.line), f.cause, f.rule)
                for f, t in fixes(repo, rel, lines, list(failures), Spans)]

    def mutants(self, repo, rel: str, line: int) -> List[Edit]:
        return [Edit(d, {rel: t}, "mutation", w, (rel, line)) for d, t, w in py_mutants(repo.text(rel), line)]


register(PythonAdapter())
