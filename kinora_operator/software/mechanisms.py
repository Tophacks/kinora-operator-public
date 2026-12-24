"""Causes, not coincidences: defect mechanisms that are wrong whatever the tests say.

A mutation says "this edit makes the test pass". A mechanism says why the code fails: a default list shared between
calls, a lambda that reads the loop variable too late, a collection changed while it is iterated. Each rule here

    recognises    the pattern in the syntax tree of a suspicious function,
    requires      the observed failure to be one that the mechanism can cause (where that can be told),
    proposes      the standard correction and names the cause in words.

The proposal is still tried and verified like every other edit. Because the pattern is a defect by itself, a passing
test is a second, independent reason to believe the repair, which is what the confidence of a repair rests on.

Rules are about the language and its standard library, never about a project. Add one by writing a generator that
takes a ``Site`` and yields ``Fix`` objects, and decorating it with ``@rule``."""
from __future__ import annotations

import ast
import builtins
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

from ..mind import code as mcode

Splice = Tuple[int, int, str]                       # byte range in the file, replacement
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
MUTATORS = {"append", "add", "update", "extend", "setdefault", "insert", "pop", "remove", "clear", "popitem", "discard", "appendleft"}
SHRINKERS = {"pop", "remove", "clear", "popitem", "discard", "add", "append", "insert", "extend", "update"}


@dataclass
class Fix:
    desc: str
    cause: str
    splices: List[Splice]
    weight: float = .95
    imports: List[str] = field(default_factory=list)
    line: int = 0
    rule: str = ""


class Site:
    """One function (or the module level) under suspicion, with what is known about the failure."""

    def __init__(self, text: str, tree: ast.Module, sp: Any, parents: Dict[ast.AST, ast.AST], fn: Optional[ast.AST],
                 failures: Sequence[Any], repo: Any, rel: str):
        self.text, self.tree, self.sp, self.parents, self.fn, self.failures = text, tree, sp, parents, fn, failures
        self.repo, self.rel = repo, rel
        self.scope = fn if fn is not None else tree
        self.types = {f.type for f in failures}
        self.msgs = "\n".join(f.msg for f in failures)

    def nodes(self, *kinds) -> Iterator[Any]:
        return (n for n in ast.walk(self.scope) if isinstance(n, kinds))

    def src(self, n) -> str:
        return self.sp.src(n)

    def replace(self, n, new: str) -> Splice:
        a, b = self.sp.span(n)
        return a, b, new

    def before(self, stmt, code: str) -> Splice:
        """``code`` as statements in front of ``stmt``, at its indentation."""
        a = self.sp.span(stmt)[0]
        return a, a, "".join(l + "\n" + " " * stmt.col_offset for l in code.split("\n"))

    def after(self, stmt, code: str) -> Splice:
        b = self.sp.span(stmt)[1]
        return b, b, "".join("\n" + " " * stmt.col_offset + l for l in code.split("\n"))

    def body_start(self):
        """The first statement after the docstring."""
        b = self.fn.body
        doc = isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) and isinstance(b[0].value.value, str)
        return b[1] if doc and len(b) > 1 else b[0]

    def stmt(self, n):
        while n is not None and not isinstance(n, ast.stmt):
            n = self.parents.get(n)
        return n

    def imported(self, name: str) -> Optional[str]:
        """The dotted origin of a module-level name, for example ``datetime.datetime``."""
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    if (a.asname or a.name) == name:
                        return a.name
            elif isinstance(n, ast.ImportFrom) and not n.level:
                for a in n.names:
                    if (a.asname or a.name) == name:
                        return "%s.%s" % (n.module, a.name)
        return None

    def origin(self, n) -> str:
        """``os.path.join`` for the node that calls it, through the file's imports."""
        parts = []
        while isinstance(n, ast.Attribute):
            parts.append(n.attr)
            n = n.value
        if not isinstance(n, ast.Name):
            return ""
        return ".".join([self.imported(n.id) or n.id] + parts[::-1])


RULES: List[Callable[[Site], Iterable[Fix]]] = []


def rule(fn):
    RULES.append(fn)
    return fn


def _name(n) -> Optional[str]:
    return n.id if isinstance(n, ast.Name) else None


def _callee(n) -> str:
    f = n.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _same(a, b) -> bool:
    return ast.dump(a) == ast.dump(b)


def _is_mutable(n) -> bool:
    return isinstance(n, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)) or \
        isinstance(n, ast.Call) and _callee(n) in ("list", "dict", "set", "defaultdict", "OrderedDict", "Counter", "deque") or \
        isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult) and any(isinstance(x, ast.List) for x in (n.left, n.right))


# ---- state shared by accident ------------------------------------------------------------------------------------------
@rule
def mutable_default(s: Site):
    if s.fn is None:
        return
    a = s.fn.args
    pairs = list(zip((getattr(a, "posonlyargs", []) + a.args)[-len(a.defaults):] if a.defaults else [], a.defaults)) + [
        (p, d) for p, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]
    for p, d in pairs:
        if not _is_mutable(d):
            continue
        name = p.arg
        used = any((isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and _name(n.func.value) == name and n.func.attr in MUTATORS)
                   or (isinstance(n, ast.Subscript) and _name(n.value) == name and not isinstance(n.ctx, ast.Load))
                   or (isinstance(n, ast.AugAssign) and _name(n.target) == name)
                   or (isinstance(n, (ast.Return, ast.Assign)) and _name(n.value) == name) for n in ast.walk(s.fn))
        if used:
            yield Fix("create the default %s of '%s' on every call" % (s.src(d), name),
                      "the default value of '%s' is created once and shared by all calls, so state leaks between them" % name,
                      [s.replace(d, "None"), s.before(s.body_start(), "if %s is None:\n    %s = %s" % (name, name, s.src(d)))], .97, line=s.fn.lineno)


@rule
def class_level_state(s: Site):
    """``items = []`` in a class body, changed through ``self``: every instance shares it."""
    for c in ast.walk(s.tree):
        if not isinstance(c, ast.ClassDef) or (s.fn is not None and s.fn not in ast.walk(c)):
            continue
        init = next((n for n in c.body if isinstance(n, FUNCS) and n.name == "__init__"), None)
        for st in c.body:
            if not (isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name) and _is_mutable(st.value)):
                continue
            name = st.targets[0].id
            on_self = lambda n: isinstance(n, ast.Attribute) and n.attr == name and _name(n.value) == "self"
            changed = any((isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and on_self(n.func.value) and n.func.attr in MUTATORS)
                          or (isinstance(n, ast.Subscript) and on_self(n.value) and not isinstance(n.ctx, ast.Load)) for n in ast.walk(c))
            if not changed or any(on_self(n) and isinstance(n.ctx, ast.Store) for n in ast.walk(c)):
                continue
            line = "self.%s = %s" % (name, s.src(st.value))
            why = "'%s' belongs to the class, so all instances change the same object" % name
            if init is not None:
                first = init.body[0]
                yield Fix("give every %s its own '%s'" % (c.name, name), why, [s.before(first, line)], .95, line=st.lineno)
            else:
                yield Fix("give every %s its own '%s'" % (c.name, name), why,
                          [s.replace(st, "def __init__(self):\n%s%s" % (" " * (st.col_offset + 4), line))], .93, line=st.lineno)


@rule
def aliased_rows(s: Site):
    for n in s.nodes(ast.BinOp):
        if isinstance(n.op, ast.Mult):
            for lst, count in ((n.left, n.right), (n.right, n.left)):
                if isinstance(lst, ast.List) and len(lst.elts) == 1 and _is_mutable(lst.elts[0]):
                    yield Fix("build a separate %s for each position" % ("row" if isinstance(lst.elts[0], (ast.List, ast.BinOp)) else "element"),
                              "multiplying a list repeats a reference: every row is the same object",
                              [s.replace(n, "[%s for _ in range(%s)]" % (s.src(lst.elts[0]), s.src(count)))], .96, line=n.lineno)
    for n in s.nodes(ast.Call):
        if _callee(n) == "fromkeys" and len(n.args) == 2 and _is_mutable(n.args[1]) and _name(n.func.value) == "dict":
            yield Fix("create a separate value for each key", "dict.fromkeys gives every key the same mutable object",
                      [s.replace(n, "{k: %s for k in %s}" % (s.src(n.args[1]), s.src(n.args[0])))], .96, line=n.lineno)


@rule
def late_binding(s: Site):
    """A function made in a loop that reads the loop's variables when it is called, after the loop has moved on."""
    for loop in s.nodes(ast.For, ast.ListComp, ast.DictComp, ast.GeneratorExp, ast.SetComp):
        gens = [loop] if isinstance(loop, ast.For) else loop.generators
        bound = {x.id for g in gens for x in ast.walk(g.target) if isinstance(x, ast.Name)}
        parts = loop.body if isinstance(loop, ast.For) else [loop.key, loop.value] if isinstance(loop, ast.DictComp) else [loop.elt]
        if isinstance(loop, ast.For):
            bound |= {t.id for b in parts for x in ast.walk(b) if isinstance(x, ast.Assign) for t in x.targets if isinstance(t, ast.Name)}
        for f in [x for p in parts for x in ast.walk(p) if isinstance(x, (ast.Lambda,) + FUNCS)]:
            up = s.parents.get(f)
            if isinstance(up, ast.keyword) and up.arg in ("key", "default_factory") or isinstance(up, ast.Call) and (
                    up.func is f or _callee(up) in ("map", "filter", "sorted", "reduce", "max", "min", "sum", "any", "all")):
                continue
            body = f.body if isinstance(f, FUNCS) else [f.body]
            a = f.args
            own = {x.arg for x in getattr(a, "posonlyargs", []) + a.args + a.kwonlyargs} | {x.arg for x in (a.vararg, a.kwarg) if x}
            free = sorted({x.id for b in body for x in ast.walk(b) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)} & bound - own)
            if not free or a.vararg or a.kwarg or a.kwonlyargs:
                continue
            extra = ", ".join("%s=%s" % (x, x) for x in free)
            last = (a.defaults or a.args or [None])[-1]
            if last is not None:
                at = s.sp.span(last)[1]
                sp = [(at, at, ", " + extra)]
            elif isinstance(f, ast.Lambda):
                at = s.sp.span(f)[0] + 6
                sp = [(at, at, " " + extra)]
            else:
                at = s.sp.raw.index(b"(", s.sp.span(f)[0]) + 1
                sp = [(at, at, extra)]
            yield Fix("bind %s when the function is created" % ", ".join(free),
                      "functions made in the loop read %s when they are called, so all of them see its last value" % ", ".join(free), sp, .96, line=f.lineno)


# ---- iteration ----------------------------------------------------------------------------------------------------------------
@rule
def changed_while_iterated(s: Site):
    for n in s.nodes(ast.For):
        it, base = n.iter, n.iter
        if isinstance(it, ast.Call) and _callee(it) == "enumerate" and it.args:
            it = base = it.args[0]
        if isinstance(base, ast.Call) and isinstance(base.func, ast.Attribute) and base.func.attr in ("items", "keys", "values") and not base.args:
            base = base.func.value
        if not isinstance(base, (ast.Name, ast.Attribute)):
            continue
        hit = any((isinstance(x, ast.Delete) and any(isinstance(t, ast.Subscript) and _same(t.value, base) for t in x.targets))
                  or (isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in SHRINKERS
                      and ast.dump(x.func.value) == ast.dump(base)) for b in n.body for x in ast.walk(b))
        if hit:
            yield Fix("iterate over a copy of %s" % s.src(base), "%s is changed while it is being iterated" % s.src(base),
                      [s.replace(it, "list(%s)" % s.src(it))], .96, line=n.lineno)


@rule
def exhausted_iterator(s: Site):
    for n in s.nodes(ast.Assign):
        v = n.value
        lazy = isinstance(v, ast.GeneratorExp) or isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in (
            "map", "filter", "zip", "reversed", "iter", "enumerate")
        if not lazy or len(n.targets) != 1 or not isinstance(n.targets[0], ast.Name):
            continue
        name = n.targets[0].id
        reads = [x for x in s.nodes(ast.Name) if x.id == name and isinstance(x.ctx, ast.Load) and (x.lineno, x.col_offset) > (n.lineno, n.col_offset)]
        if len(reads) < 2 or any(isinstance(s.parents.get(x), ast.Call) and _callee(s.parents[x]) == "next" for x in reads):
            continue
        text = s.src(v)
        new = "[%s]" % text[1:-1] if isinstance(v, ast.GeneratorExp) and text.startswith("(") else "list(%s)" % text
        yield Fix("keep the values of '%s' in a list" % name, "'%s' is an iterator: the first use consumes it and the next sees nothing" % name,
                  [s.replace(v, new)], .95, line=n.lineno)


@rule
def two_effects_in_one_expression(s: Site):
    """``a.pop() - a.pop()``: the operands are taken in reading order, the reverse of how they were pushed."""
    for n in s.nodes(ast.BinOp):
        if isinstance(n.op, (ast.Sub, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)) and isinstance(n.left, ast.Call) and _same(n.left, n.right) \
                and _callee(n.left) in ("pop", "popleft") and not n.left.args:
            st = s.stmt(n)
            taken = {x.id for x in ast.walk(s.scope) if isinstance(x, ast.Name)} | {x.arg for x in ast.walk(s.scope) if isinstance(x, ast.arg)}
            var = next(v for v in ("right", "right_operand", "operand_2") if v not in taken)
            yield Fix("take the right operand first", "the value on top of the stack is the right operand, but it is used as the left one",
                      [s.before(st, "%s = %s" % (var, s.src(n.right))), s.replace(n.right, var)], .92, line=n.lineno)


@rule
def no_progress(s: Site):
    """A search interval that can stay the same for ever."""
    for w in s.nodes(ast.While):
        mids = {}
        for x in ast.walk(w):
            if isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name) and any(
                    isinstance(y, ast.BinOp) and isinstance(y.op, (ast.FloorDiv, ast.RShift)) for y in ast.walk(x.value)):
                mids[x.targets[0].id] = {y.id for y in ast.walk(x.value) if isinstance(y, ast.Name)}
        test = w.test
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.left, ast.Name) and isinstance(test.comparators[0], ast.Name)):
            continue
        lo, hi = test.left.id, test.comparators[0].id
        for x in ast.walk(w):
            if isinstance(x, ast.Assign) and len(x.targets) == 1 and _name(x.value) in mids and {lo, hi} <= mids[_name(x.value)]:
                t, m = _name(x.targets[0]), _name(x.value)
                if t == lo:
                    yield Fix("%s = %s + 1" % (lo, m), "when the interval has one element left, %s = %s changes nothing and the loop never ends" % (lo, m),
                              [s.replace(x.value, m + " + 1")], .94, line=x.lineno)
                elif t == hi and isinstance(test.ops[0], ast.LtE):
                    yield Fix("%s = %s - 1" % (hi, m), "with '<=' the interval never gets empty when %s = %s" % (hi, m),
                              [s.replace(x.value, m + " - 1")], .94, line=x.lineno)


# ---- errors and missing cases ---------------------------------------------------------------------------------------------------
@rule
def handler_too_narrow(s: Site):
    """The code already expects this step to fail and handles it, but not for the error that occurs."""
    for f in s.failures:
        cls = getattr(builtins, f.type.split(".")[-1], None)
        if not (isinstance(cls, type) and issubclass(cls, Exception)) or cls in (AssertionError, NameError, AttributeError, SyntaxError, ImportError):
            continue
        lines = {x["line"] for x in f.frames if x["file"] == s.rel}
        for t in s.nodes(ast.Try):
            if not any(b.lineno <= l <= b.end_lineno for b in t.body for l in lines) or not t.handlers:
                continue
            h = t.handlers[0]
            if len(t.handlers) != 1 or h.type is None or any(isinstance(x, ast.Raise) and x.exc is None for x in h.body):
                continue
            new = "(%s, %s)" % (", ".join(s.src(e) for e in h.type.elts) if isinstance(h.type, ast.Tuple) else s.src(h.type), cls.__name__)
            yield Fix("also handle %s" % cls.__name__, "the fallback covers %s, but this step fails with %s" % (s.src(h.type), cls.__name__),
                      [s.replace(h.type, new)], .93, line=h.lineno)


@rule
def incomplete_table(s: Site):
    """A lookup table over an enumeration misses a member, and its values follow from the members' names."""
    keys = {m for f in s.failures if f.type == "KeyError" for m in re.findall(r"<(\w+\.\w+): ", f.msg) + re.findall(r"^(\w+\.\w+)$", f.msg.strip())}
    forms = [str.title, str.lower, str.upper, str.capitalize]
    spaced = lambda f: lambda x: f(x.replace("_", " "))
    for key in sorted(keys):
        member = key.split(".")[1]
        for d in ast.walk(s.tree):
            if not isinstance(d, ast.Dict) or len(d.keys) < 2:
                continue
            have = {s.src(k).split(".")[-1]: v for k, v in zip(d.keys, d.values) if isinstance(k, ast.Attribute)}
            if len(have) != len(d.keys) or member in have or not all(isinstance(v, ast.Constant) and isinstance(v.value, str) for v in have.values()):
                continue
            for form in [g for f in forms for g in (f, spaced(f))]:
                if all(form(k) == v.value for k, v in have.items()):
                    prefix = s.src(d.keys[-1]).rsplit(".", 1)[0]
                    at = s.sp.span(d.values[-1])[1]
                    yield Fix("add %s.%s to the table" % (prefix, member), "the table has no entry for %s" % key,
                              [(at, at, ", %s.%s: %r" % (prefix, member, form(member)))], .85, line=d.lineno)
                    break


@rule
def changed_return(s: Site):
    """A project function returns a dictionary, but this caller still treats the result as a tuple."""
    for n in s.nodes(ast.Assign, ast.Subscript):
        call = n.value if isinstance(n.value, ast.Call) else None
        if call is None:
            continue
        keys = _returned_keys(s, _callee(call))
        if not keys:
            continue
        if isinstance(n, ast.Subscript):
            i = n.slice
            if isinstance(i, ast.Constant) and isinstance(i.value, int) and not isinstance(i.value, bool) and -len(keys) <= i.value < len(keys):
                yield Fix("read %r from the result of %s()" % (keys[i.value], _callee(call)), "%s() returns a dictionary with %s, not a tuple" % (
                    _callee(call), ", ".join(keys)), [s.replace(i, repr(keys[i.value]))], .92, line=n.lineno)
        elif len(n.targets) == 1 and isinstance(n.targets[0], ast.Tuple) and all(isinstance(t, ast.Name) for t in n.targets[0].elts):
            names = [t.id for t in n.targets[0].elts]
            if len(names) != len(keys):
                continue
            used = [x if x not in ("_", "__") else None for x in names]
            pick = [x if x in keys else k for x, k in zip(names, keys)]
            var = next(v for v in ("result", "found", "values") if v not in names)
            code = "\n".join(["%s = %s" % (var, s.src(call))] + ["%s = %s[%r]" % (u, var, k) for u, k in zip(used, pick) if u])
            yield Fix("read the parts of %s() by name" % _callee(call), "%s() returns a dictionary with %s, not a tuple" % (_callee(call), ", ".join(keys)),
                      [s.replace(n, code.replace("\n", "\n" + " " * n.col_offset))], .92, line=n.lineno)


def _returned_keys(s: Site, name: str) -> Optional[List[str]]:
    """Keys of the dictionary literal that every return of the project's only function of this name builds."""
    ds = [d for d in s.repo.definitions(name, "python") if d[1].kind in ("function", "method")] if name else []
    if len(ds) != 1:
        return None
    fn = next((n for n in ast.walk(ast.parse(s.repo.text(ds[0][0]))) if isinstance(n, FUNCS) and n.name == name and n.end_lineno == ds[0][1].end), None)
    rets = [n.value for n in ast.walk(fn) if isinstance(n, ast.Return)] if fn else []
    if not rets or not all(isinstance(r, ast.Dict) and r.keys and all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in r.keys) for r in rets):
        return None
    keys = [k.value for k in rets[0].keys]
    return keys if all([k.value for k in r.keys] == keys for r in rets) else None


# ---- values that look alike -------------------------------------------------------------------------------------------------------
@rule
def naive_and_aware_time(s: Site):
    if "offset-naive and offset-aware" not in s.msgs:
        return
    for n in ast.walk(s.tree):
        if isinstance(n, ast.Call) and not n.args and not n.keywords and s.origin(n.func) in ("datetime.datetime.now", "datetime.datetime.utcnow"):
            base = s.src(n.func).rsplit(".", 1)[0]
            zone = base.rsplit(".", 1)[0] + ".timezone.utc" if "." in base else "timezone.utc"
            imp = [] if "." in base or s.imported("timezone") else ["from datetime import timezone"]
            yield Fix("use the current time in UTC", "a time without a zone is compared with one that has a zone",
                      [s.replace(n, "%s.now(%s)" % (base, zone))], .97, imp, n.lineno)


@rule
def text_order_of_numbers(s: Site):
    """Strings with numbers in them compare character by character: '10' sorts before '9'."""
    vals = " ".join(str(x) for f in s.failures for x in (f.expected, f.actual, f.msg) if x)
    if not s.types & {"AssertionError"} or not re.search(r"['\"][^'\"]*\d[^'\"]*['\"]", vals):
        return
    for n in s.nodes(ast.Call):
        name = _callee(n)
        if any(k.arg == "key" for k in n.keywords) or not (name in ("max", "min", "sorted") and isinstance(n.func, ast.Name) and len(n.args) == 1
                                                           or name == "sort" and not n.args):
            continue
        at = s.sp.span(n)[1] - 1
        key = r'key=lambda s: [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s)]'
        yield Fix("compare the numbers in the text as numbers", "the values are strings, so 10 orders before 9",
                  [(at, at, (", " if n.args or n.keywords else "") + key)], .86, [] if s.imported("re") else ["import re"], n.lineno)


@rule
def binary_rounding(s: Site):
    """round() works on the binary value and rounds halves to even."""
    if not s.types & {"AssertionError"}:
        return
    for n in s.nodes(ast.Call):
        if not (isinstance(n.func, ast.Name) and n.func.id == "round" and n.args):
            continue
        digits = n.args[1].value if len(n.args) == 2 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, int) else 0 if len(n.args) == 1 else None
        if digits is None or digits < 0 or not _off_by_last_digit(s.failures, digits):
            continue
        x = n.args[0]
        if isinstance(x, ast.Call) and _callee(x) == "float" and len(x.args) == 1:
            x = x.args[0]
        unit = "1" if not digits else "0." + "0" * (digits - 1) + "1"
        yield Fix("round halves up in decimal", "a decimal half such as 2.675 has no exact binary value, so round() goes the wrong way",
                  [s.replace(n, '%s(Decimal(str(%s)).quantize(Decimal("%s"), ROUND_HALF_UP))' % ("float" if digits else "int", s.src(x), unit))], .88,
                  ["from decimal import ROUND_HALF_UP, Decimal"], n.lineno)


def _off_by_last_digit(failures, digits: int) -> bool:
    for f in failures:
        try:
            a, e = (float(str(x).strip("'\"")) for x in (f.actual, f.expected))
        except (TypeError, ValueError):
            continue
        if abs(abs(a - e) - 10 ** -digits) < 10 ** -(digits + 3):
            return True
    return False


@rule
def greedy_pattern(s: Site):
    for n in s.nodes(ast.Constant):
        if not isinstance(n.value, str) or not s.types & {"AssertionError"}:
            continue
        up = s.parents.get(n)
        if not (isinstance(up, ast.Call) and s.origin(up.func).startswith("re.")) or up.args[:1] != [n]:
            continue
        a, b = s.sp.span(n)
        text = s.sp.raw[a:b].decode()
        new = re.sub(r"(?<!\\)\.([*+])(?![?+])(?=[^'\"$])", r".\1?", text)
        if new != text:
            yield Fix("match as little as possible", "'.*' runs to the last delimiter instead of the next one", [(a, b, new)], .9, line=n.lineno)


@rule
def text_encoding(s: Site):
    if not s.types & {"UnicodeDecodeError"}:
        return
    docs = s.repo.documentation() if hasattr(s.repo, "documentation") else ""
    named = [enc for rx, enc in ((r"8859-1\b|latin-?1", "latin-1"), (r"8859-15", "iso-8859-15"), (r"(?:cp|windows-?)125[0-8]", None), (r"utf-?16", "utf-16"),
                                 (r"shift[-_]?jis", "shift_jis"), (r"\bgbk\b", "gbk"), (r"big5", "big5"), (r"koi8-r", "koi8-r"), (r"cp437", "cp437"))
             for m in [re.search(rx, docs, re.I)] if m for enc in [enc or "cp" + m.group(0)[-4:]]]
    for n in s.nodes(ast.Call):
        if _callee(n) not in ("open", "read_text", "decode"):
            continue
        for enc in dict.fromkeys(named + ["cp1252", "latin-1"]):
            kw = next((k.value for k in n.keywords if k.arg == "encoding"), n.args[0] if _callee(n) == "decode" and n.args else None)
            at = s.sp.span(n)[1] - 1
            yield Fix("read the file as %s" % enc, "the file is not UTF-8%s" % ("; the documentation says it is %s" % enc if enc in named else ""),
                      [s.replace(kw, repr(enc).replace("'", '"')) if kw is not None else (at, at, (", " if n.args else "") + 'encoding="%s"' % enc)],
                      .95 if enc in named else .55, line=n.lineno)


# ---- asynchronous calls ---------------------------------------------------------------------------------------------------------------
@rule
def not_awaited(s: Site):
    if "coroutine" not in s.msgs:
        return
    known = {n.name for p, u in s.repo.units.items() if u.language == "python" and not u.error
             for n in ast.walk(ast.parse(s.repo.text(p))) if isinstance(n, ast.AsyncFunctionDef)}
    for n in s.nodes(ast.Call):
        up = s.parents.get(n)
        if _callee(n) not in known or isinstance(up, ast.Await) or isinstance(up, ast.Call) and _callee(up) in ("run", "create_task", "gather", "ensure_future", "wait_for"):
            continue
        if isinstance(s.fn, ast.AsyncFunctionDef):
            text = "(await %s)" % s.src(n) if isinstance(up, (ast.Attribute, ast.Subscript)) else "await " + s.src(n)
            yield Fix("await %s()" % _callee(n), "%s() is asynchronous: without await the caller gets a coroutine, not its result" % _callee(n),
                      [s.replace(n, text)], .97, line=n.lineno)
        else:
            yield Fix("run %s() to completion" % _callee(n), "%s() is asynchronous: the caller gets a coroutine, not its result" % _callee(n),
                      [s.replace(n, "asyncio.run(%s)" % s.src(n))], .94, [] if s.imported("asyncio") else ["import asyncio"], n.lineno)


# ---- calls and contracts --------------------------------------------------------------------------------------------------------------
@rule
def arguments_in_wrong_order(s: Site):
    """The caller's variables have the names of the parameters, in another order."""
    for n in s.nodes(ast.Call):
        args = [_name(a) for a in n.args]
        if len(args) < 2 or None in args or len(set(args)) != len(args):
            continue
        for _, d in s.repo.definitions(_callee(n), "python")[:3]:
            params = [p for p in d.params if p not in ("self", "cls") and p[0] != "*"]
            if set(args) <= set(params) and [p for p in params if p in args] != args and params[:len(args)] == [p for p in params if p in args]:
                yield Fix("pass the arguments of %s in its order" % _callee(n), "%s(%s) is called with (%s)" % (_callee(n), ", ".join(params), ", ".join(args)),
                          [s.replace(a, p) for a, p in zip(n.args, params)], .95, line=n.lineno)


@rule
def recency_not_recorded(s: Site):
    """An OrderedDict that evicts its oldest entry, but never moves an entry that is used again."""
    for c in ast.walk(s.tree):
        if not isinstance(c, ast.ClassDef) or (s.fn is not None and s.fn not in ast.walk(c)):
            continue
        evicted = [n.func.value for n in ast.walk(c) if isinstance(n, ast.Call) and _callee(n) == "popitem" and any(
            k.arg == "last" and isinstance(k.value, ast.Constant) and k.value.value is False for k in n.keywords)]
        if not evicted or any(isinstance(n, ast.Call) and _callee(n) == "move_to_end" for n in ast.walk(c)):
            continue
        d, splices = s.src(evicted[0]), []
        for m in [x for x in c.body if isinstance(x, FUNCS) and x.name != "__init__"]:
            for n in ast.walk(m):
                if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Subscript) and s.src(n.targets[0].value) == d:
                    splices.append(s.after(n, "%s.move_to_end(%s)" % (d, s.src(n.targets[0].slice))))
                elif isinstance(n, ast.Return) and n.value is not None:
                    v = n.value
                    k = v.args[0] if isinstance(v, ast.Call) and _callee(v) == "get" and v.args and s.src(v.func.value) == d else \
                        v.slice if isinstance(v, ast.Subscript) and s.src(v.value) == d else None
                    if k is not None:
                        splices.append(s.before(n, "if %s in %s:\n    %s.move_to_end(%s)" % (s.src(k), d, d, s.src(k))))
        if splices:
            yield Fix("record each use of an entry", "the oldest entry is evicted, but reading or updating an entry does not make it recent", splices, .9, line=c.lineno)


# ---- input that becomes code -----------------------------------------------------------------------------------------------------------
def _pieces(s: Site, n) -> Optional[List[Any]]:
    """A string expression as constant text and embedded expressions, or None."""
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return [n.value]
    if isinstance(n, ast.JoinedStr):
        out: List[Any] = []
        for v in n.values:
            if isinstance(v, ast.FormattedValue):
                if v.format_spec is not None or v.conversion not in (-1, None):
                    return None
                out.append(v.value)
            else:
                out.append(v.value)
        return out
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = _pieces(s, n.left), _pieces(s, n.right)
        return a + b if a is not None and b is not None else None
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod) and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str):
        args = n.right.elts if isinstance(n.right, ast.Tuple) else [n.right]
        text = re.split(r"%s", n.left.value)
        if len(text) != len(args) + 1 or any(re.search(r"%(?!%)", t) for t in text):
            return None
        return [x for i, t in enumerate(text) for x in ([t.replace("%%", "%")] + ([args[i]] if i < len(args) else []))]
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format" and isinstance(n.func.value, ast.Constant) and not n.keywords:
        text = re.split(r"\{\d?\}", str(n.func.value.value))
        if len(text) != len(n.args) + 1:
            return None
        return [x for i, t in enumerate(text) for x in ([t] + ([n.args[i]] if i < len(n.args) else []))]
    return [n] if isinstance(n, (ast.Name, ast.Attribute, ast.Subscript, ast.Call)) else None


def _literal(text: str) -> str:
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


@rule
def value_in_sql(s: Site):
    for n in s.nodes(ast.Call):
        if _callee(n) not in ("execute", "executemany") or len(n.args) != 1:
            continue
        ps = _pieces(s, n.args[0])
        if not ps or not any(isinstance(p, ast.AST) for p in ps) or not any(isinstance(p, str) for p in ps):
            continue
        ps = [p for p in ps if p != ""]
        sql, vals, ok, i = "", [], True, 0
        while i < len(ps):
            p = ps[i]
            if isinstance(p, str):
                sql += p
                i += 1
                continue
            nxt = ps[i + 1] if i + 1 < len(ps) and isinstance(ps[i + 1], str) else ""
            if sql.count("'") % 2:                                  # inside a quoted literal: 'prefix <value> suffix'
                if "'" not in nxt:
                    ok = False
                    break
                pre, post = sql[sql.rindex("'") + 1:], nxt[:nxt.index("'")]
                sql = sql[:sql.rindex("'")] + "?"
                vals.append(" + ".join(([_literal(pre)] if pre else []) + [s.src(p)] + ([_literal(post)] if post else [])))
                ps[i + 1] = nxt[nxt.index("'") + 1:]
            elif re.search(r"(?i)\b(from|into|table|update|join|by|limit|offset|select)\s+$|[\w.\"]$", sql):
                ok = False                                          # a table or column name cannot be bound
                break
            else:
                sql += "?"
                vals.append(s.src(p))
            i += 1
        if ok and vals:
            yield Fix("pass %s as a bound parameter" % ", ".join(vals), "the value becomes part of the SQL text, so a quote in it changes the statement",
                      [s.replace(n.args[0], "%s, (%s,)" % (_literal(sql), ", ".join(vals)))], .94, line=n.lineno)


@rule
def value_in_shell(s: Site):
    for n in s.nodes(ast.Call):
        shell = any(k.arg == "shell" and isinstance(k.value, ast.Constant) and k.value.value is True for k in n.keywords)
        if not (shell or s.origin(n.func) in ("os.system", "os.popen")) or not n.args:
            continue
        ps = _pieces(s, n.args[0])
        embedded = [p for p in ps or [] if isinstance(p, ast.AST) and not (isinstance(p, ast.Call) and _callee(p) == "quote")]
        if not embedded or len(ps or []) < 2:
            continue
        expr = " + ".join(_literal(p) if isinstance(p, str) else s.src(p) if p not in embedded else "shlex.quote(%s)" % s.src(p) for p in ps if p != "")
        yield Fix("quote %s for the shell" % ", ".join(s.src(p) for p in embedded), "the shell splits and interprets the value",
                  [s.replace(n.args[0], expr)], .93, [] if s.imported("shlex") else ["import shlex"], n.lineno)


@rule
def loader_builds_objects(s: Site):
    for n in s.nodes(ast.Call):
        if s.origin(n.func) not in ("yaml.load", "yaml.load_all"):
            continue
        ld = next((k.value for k in n.keywords if k.arg == "Loader"), n.args[1] if len(n.args) > 1 else None)
        base = s.src(n.func).rsplit(".", 1)[0] if isinstance(n.func, ast.Attribute) else "yaml"
        if ld is not None and s.src(ld).split(".")[-1] in ("SafeLoader", "CSafeLoader"):
            continue
        at = s.sp.span(n)[1] - 1
        yield Fix("load plain data only", "this loader creates arbitrary Python objects from the document",
                  [s.replace(ld, base + ".SafeLoader") if ld is not None else (at, at, ", Loader=%s.SafeLoader" % base)], .95, line=n.lineno)


@rule
def path_leaves_folder(s: Site):
    """The test demands an error for a path outside the folder that names are joined to."""
    m = re.search(r"DID NOT RAISE (?:<class '(?:\w+\.)*)?(\w+)|(\w+) not raised", s.msgs)
    if not m:
        return
    err = m.group(1) or m.group(2)
    for n in s.nodes(ast.Return):
        v = n.value
        if isinstance(v, ast.Call) and s.origin(v.func) == "os.path.join" and len(v.args) >= 2:
            root = s.src(v.args[0])
            mod = s.src(v.func).rsplit(".", 1)[0]
        elif isinstance(v, ast.BinOp) and isinstance(v.op, ast.Div):
            root, mod = s.src(v.left), "os.path"
        else:
            continue
        ind = "\n" + " " * n.col_offset
        body = ind.join(["root = %s.realpath(%s)" % (mod, root), "path = %s.realpath(%s)" % (mod, s.src(v)),
                         "if %s.commonpath([root, path]) != root:" % mod, '    raise %s("%%s is outside %%s" %% (path, root))' % err,
                         "return path" if isinstance(v, ast.Call) else "return type(%s)(path)" % root])
        yield Fix("refuse a path outside %s" % root, "a name such as '../x' or an absolute path leaves the folder", [s.replace(n, body)], .9,
                  [] if mod != "os.path" or s.imported("os") else ["import os"], n.lineno)


# ---- entry point ----------------------------------------------------------------------------------------------------------------------
def splice(raw: bytes, parts: Sequence[Splice]) -> Optional[str]:
    last = len(raw) + 1
    for a, b, new in sorted(parts, key=lambda x: (x[0], x[1]), reverse=True):
        if b > last:
            return None                                              # overlapping corrections are not combined
        raw, last = raw[:a] + new.encode("utf-8") + raw[b:], a
    return raw.decode("utf-8")


def fixes(repo: Any, rel: str, lines: Iterable[int], failures: Sequence[Any], spans: Any) -> Iterator[Tuple[Fix, str]]:
    """(fix, new text) for every rule that recognises a defect in the functions that contain ``lines``."""
    text = repo.text(rel)
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return
    parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
    scopes: List[Optional[ast.AST]] = []
    for l in lines:
        fn = None
        for n in ast.walk(tree):
            if isinstance(n, FUNCS) and n.lineno <= l <= n.end_lineno and (fn is None or n.lineno >= fn.lineno):
                fn = n
        if fn not in scopes:
            scopes.append(fn)
    seen: Set[str] = set()
    for fn in scopes:
        s = Site(text, tree, spans(text), parents, fn, failures, repo, rel)
        for r in RULES:
            try:
                found = list(r(s))
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                continue                                             # an unusual tree is no reason to stop the search
            for f in found:
                new = splice(s.sp.raw, f.splices)
                for imp in f.imports if new else ():
                    new = mcode._add_import(new, imp)
                if new and new != text and new not in seen:
                    seen.add(new)
                    try:
                        ast.parse(new)
                    except (SyntaxError, ValueError):
                        continue
                    f.desc, f.rule = "line %d: %s" % (f.line, f.desc), r.__name__
                    yield f, new
