"""Defect mechanisms of JavaScript, TypeScript, Go and Rust. The counterpart of ``mechanisms`` (Python), on tokens.

Every rule names a pitfall of the language or its standard library and the usual correction. A rule yields
``(description, cause, splices, weight, needs)`` where ``needs`` is an import the correction depends on, or ''."""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

from .lex import Tok, match_brackets, split_args, tokens

JS = ("javascript", "typescript")
RULES: List[Tuple[Tuple[str, ...], Callable]] = []


def rule(*langs):
    def deco(fn):
        RULES.append((langs, fn))
        return fn
    return deco


class Site:
    def __init__(self, repo: Any, rel: str, lang: str, first: int, last: int, failures: Sequence[Any]):
        self.repo, self.rel, self.lang, self.first, self.last, self.failures = repo, rel, lang, first, last, failures
        self.text = repo.text(rel)
        self.toks = tokens(self.text, lang)
        self.pairs, _ = match_brackets(self.toks)
        self.opener = {v: k for k, v in self.pairs.items()}
        self.on = [k for k, t in enumerate(self.toks) if first <= t.line <= last]
        self.msgs = "\n".join("%s %s %s" % (f.msg, f.expected, f.actual) for f in failures)
        sym = repo.units[rel].enclosing(first)
        self.params = list(sym.params) if sym else []

    def t(self, k: int) -> str:
        return self.toks[k].text if 0 <= k < len(self.toks) else ""

    def src(self, a: int, b: int) -> str:
        """Text of the tokens a..b, both included."""
        return self.text[self.toks[a].start:self.toks[b].end]

    def span(self, a: int, b: int) -> Tuple[int, int]:
        return self.toks[a].start, self.toks[b].end

    def receiver(self, dot: int) -> int:
        """First token of the expression in front of the '.' at ``dot``."""
        k = dot - 1
        while k >= 0:
            if k in self.opener:
                k = self.opener[k]
                if self.toks[k - 1].kind == "id" and k and self.t(k - 1) not in ("return", "await", "in", "of", "if", "case") or self.t(k - 1) in (")", "]"):
                    k -= 1
                    continue
            if self.t(k - 1) in (".", "?.", "::"):
                k -= 2
                continue
            return k
        return 0

    def calls(self, name: str) -> Iterator[Tuple[int, int, int]]:
        """(name token, opening, closing) for ``x.name(...)``."""
        for k in self.on:
            if self.t(k) == name and self.t(k - 1) in (".", "?.") and self.t(k + 1) == "(" and k + 1 in self.pairs:
                yield k, k + 1, self.pairs[k + 1]


# ---- JavaScript and TypeScript -------------------------------------------------------------------------------------------
@rule(*JS)
def sort_as_text(s: Site):
    for k, a, b in s.calls("sort"):
        if b == a + 1:
            p = s.toks[b].start
            yield ("compare the values as numbers", "sort() without a comparison orders by text, so 10 comes before 9", [(p, p, "(x, y) => x - y")], .92, "")


@rule(*JS)
def input_changed_in_place(s: Site):
    for name in ("sort", "reverse", "splice"):
        for k, a, b in s.calls(name):
            r = s.receiver(k - 1)
            if name != "splice" and r == k - 2 and s.t(r) in s.params:
                yield ("work on a copy of %s" % s.t(r), "%s() changes the caller's array" % name, [(*s.span(r, r), "[...%s]" % s.t(r))], .6, "")


def _async_names(s: Site) -> Set[str]:
    out = set()
    for p, u in s.repo.units.items():
        if u.language in JS:
            out |= set(re.findall(r"\basync\s+(?:function\s*\*?\s*)?([\w$]+)\s*\(", s.repo.text_or_empty(p)))
            out |= set(re.findall(r"([\w$]+)\s*[=:]\s*async\b", s.repo.text_or_empty(p)))
    return out - {"function"}


@rule(*JS)
def promise_not_awaited(s: Site):
    known = _async_names(s)
    for k in s.on:
        if s.toks[k].kind != "id" or s.t(k) not in known or s.t(k + 1) != "(" or k + 1 not in s.pairs or s.t(k - 1) in ("function", "async"):
            continue
        r = s.receiver(k - 1) if s.t(k - 1) in (".", "?.") else k
        end = s.pairs[k + 1]
        if s.t(r - 1) in ("await", "return", "=>", "void", "new") or s.t(end + 1) in ("{", ".") and s.t(end + 2) in ("then", "catch", "finally"):
            continue
        if any(s.t(j) in ("all", "allSettled", "race", "any") and s.t(j - 2) == "Promise" for j in range(max(0, r - 12), r)):
            continue
        # the innermost function around the call has to be asynchronous
        depth, j = 0, r
        while j > 0:
            j -= 1
            if j in s.opener:
                j = s.opener[j]
            elif s.t(j) == "{":
                head = " ".join(s.t(i) for i in range(max(0, j - 40), j))
                m = re.search(r"(async )?(?:function(?: \w+)? )?(?:[\w$]+ )?\([^()]*(?:\([^()]*\)[^()]*)*\)(?: : [^{]*)?(?: =>)? $", head + " ")
                if m and not re.search(r"\b(if|for|while|switch|catch) \($", (head + " ")[:m.start() + 12]) and not re.match(r"(if|for|while|switch|catch)\b", m.group(0)):
                    depth = 1 if m.group(1) else -1
                    break
        if depth == 1:
            member = s.t(end + 1) in (".", "[", "?.")
            a, b = s.span(r, end)
            yield ("await %s()" % s.t(k), "%s() is asynchronous: without await the caller gets a promise, not its result" % s.t(k),
                   [(a, a, "(await " if member else "await "), (b, b, ")" if member else "")], .95, "")


@rule(*JS)
def zero_taken_for_missing(s: Site):
    for k in s.on:
        if s.t(k) == "||" and (s.toks[k + 1].kind in ("num", "str") or s.t(k + 1) in ("true", "[", "{") or s.toks[k + 1].kind == "id" and s.t(k + 1).isupper()):
            yield ("use the default only for a missing value", "'||' also replaces 0, '' and false", [(*s.span(k, k), "??")], .8, "")


@rule(*JS)
def shared_fill(s: Site):
    for k, a, b in s.calls("fill"):
        if s.t(a + 1) not in ("[", "{", "new"):
            continue
        r = s.receiver(k - 1)
        m = re.match(r"(?:new\s+)?Array\((.*)\)$", s.src(r - 1 if s.t(r - 1) == "new" else r, k - 2), re.S)
        if m:
            r = r - 1 if s.t(r - 1) == "new" else r
            v = s.src(a + 1, b - 1)
            yield ("create a separate element for each position", "fill() puts the same object at every position",
                   [(*s.span(r, b), "Array.from({ length: %s }, () => %s)" % (m.group(1), "(%s)" % v if v[0] == "{" else v))], .95, "")


@rule(*JS)
def loop_over_keys(s: Site):
    for k in s.on:
        if s.t(k) == "in" and s.t(k - 2) in ("const", "let", "var") and s.t(k - 3) == "(" and s.t(k - 4) == "for":
            yield ("loop over the values", "for...in visits the keys, as text", [(*s.span(k, k), "of")], .7, "")


@rule(*JS)
def callback_gets_index(s: Site):
    for k, a, b in s.calls("map"):
        if b == a + 2 and s.t(a + 1) == "parseInt":
            yield ("convert with Number", "map() passes the index as the second argument, which parseInt takes for the number base", [(*s.span(a + 1, a + 1), "Number")], .95, "")


@rule(*JS)
def shared_loop_variable(s: Site):
    for k in s.on:
        if s.t(k) == "var" and s.t(k - 1) == "(" and s.t(k - 2) == "for":
            yield ("give each round its own variable", "functions made in the loop share one 'var' and see its last value", [(*s.span(k, k), "let")], .85, "")


@rule(*JS)
def only_first_match(s: Site):
    for k, a, b in s.calls("replace"):
        args = split_args(s.toks, a, b)
        if len(args) == 2 and args[0][1] - args[0][0] == 1:
            t = s.toks[args[0][0]]
            if t.kind == "str" and t.text[0] in "'\"":
                yield ("replace every occurrence", "replace() with text changes only the first occurrence", [(*s.span(k, k), "replaceAll")], .85, "")
            elif t.kind == "regex" and "g" not in t.text[t.text.rindex("/"):]:
                yield ("replace every occurrence", "without the g flag only the first match is replaced", [(t.end, t.end, "g")], .85, "")


@rule(*JS)
def greedy_pattern(s: Site):
    for k in s.on:
        if s.toks[k].kind == "regex":
            new = re.sub(r"(?<!\\)\.([*+])(?![?+])(?=[^/$])", r".\1?", s.t(k))
            if new != s.t(k):
                yield ("match as little as possible", "'.*' runs to the last delimiter instead of the next one", [(*s.span(k, k), new)], .85, "")


# ---- Go ------------------------------------------------------------------------------------------------------------------------
@rule("go")
def write_to_nil_map(s: Site):
    if "assignment to entry in nil map" not in s.msgs:
        return
    for m in re.finditer(r"(?m)^([ \t]*)var (\w+) (map\[[^\]\n]+\][^\s={]+)[ \t]*$", s.text):
        yield ("create the map %s" % m.group(2), "writing to a map that was never created panics", [(m.start(), m.end(), "%s%s := make(%s)" % (m.group(1), m.group(2), m.group(3)))], .96, "")
    for k in s.on:                                            # x.field[key] = v
        if s.t(k) == "[" and k in s.pairs and s.t(s.pairs[k] + 1) in ("=", "+=", "++", "-=") and s.toks[k - 1].kind == "id" and s.t(k - 2) == ".":
            r, field = s.receiver(k - 2), s.t(k - 1)
            m = next((m for p, u in s.repo.units.items() if u.language == "go" for m in [re.search(
                r"(?m)^\s*%s\s+(map\[[^\]\n]+\]\S+)" % re.escape(field), s.repo.text_or_empty(p))] if m), None)
            if m:
                target, a = s.src(r, k - 1), s.text.rfind("\n", 0, s.toks[r].start) + 1
                ind = re.match(r"[ \t]*", s.text[a:]).group(0)
                yield ("create the map %s before the first write" % target, "writing to a map that was never created panics",
                       [(a, a, "%sif %s == nil {\n%s\t%s = make(%s)\n%s}\n" % (ind, target, ind, target, m.group(1), ind))], .95, "")


@rule("go")
def division_before_conversion(s: Site):
    for k in s.on:
        if s.t(k) in ("float64", "float32") and s.t(k + 1) == "(" and k + 1 in s.pairs:
            e = s.pairs[k + 1]
            cut = [j for j in range(k + 2, e) if s.t(j) == "/" and not any(s.t(i) in ("(", "[") and i in s.pairs and s.pairs[i] > j for i in range(k + 2, j))]
            if cut:
                j = cut[-1]
                yield ("divide after converting", "the integer division already dropped the fraction before the conversion",
                       [(*s.span(k, e), "%s(%s) / %s(%s)" % (s.t(k), s.src(k + 2, j - 1), s.t(k), s.src(j + 1, e - 1)))], .93, "")


@rule("go")
def bytes_for_characters(s: Site):
    if not re.search(r"[^\x00-\x7f]", s.msgs + "".join(s.repo.text_or_empty(p) for p in {f.test_file for f in s.failures if f.test_file})):
        return
    for k in s.on:
        if s.t(k) == "len" and s.t(k + 1) == "(" and s.pairs.get(k + 1) == k + 3 and s.t(k + 2) in s.params:
            yield ("count characters", "len of a string counts bytes, not characters", [(*s.span(k, k), "utf8.RuneCountInString")], .85, "unicode/utf8")
            yield ("count characters", "len of a string counts bytes, not characters", [(*s.span(k + 2, k + 2), "[]rune(%s)" % s.t(k + 2))], .8, "")
    for p in s.params:
        hits = [k for k in s.on if s.t(k) == p and s.t(k + 1) == "[" and s.t(k - 1) != "."]
        ln = [k for k in s.on if s.t(k) == p and s.t(k - 1) == "(" and s.t(k - 2) == "len"]
        if hits:
            yield ("index characters of %s" % p, "indexing a string gives bytes, not characters", [(*s.span(k, k), "[]rune(%s)" % p) for k in hits + ln], .8, "")


@rule("go")
def loop_variable_shared(s: Site):
    """Before Go 1.22 a closure or pointer taken in a loop refers to the one variable of the whole loop."""
    m = re.search(r"(?m)^go 1\.(\d+)", s.repo.text_or_empty("go.mod"))
    if not m or int(m.group(1)) >= 22:
        return
    for k in s.on:
        if s.t(k) == "for":
            j = next((i for i in range(k, min(k + 30, len(s.toks))) if s.t(i) == "{" and i in s.pairs), None)
            if j is None:
                continue
            head = [s.t(i) for i in range(k + 1, j)]
            names = [x for x in head[:head.index(":=")] if x not in (",", "_")] if ":=" in head else []
            body = s.src(j, s.pairs[j])
            used = [x for x in names if re.search(r"func\s*\([^)]*\)[^{]*\{[^}]*\b%s\b|&%s\b" % (x, x), body)]
            if used:
                yield ("give each round its own %s" % ", ".join(used), "the closure or pointer refers to the loop's single variable",
                       [(s.toks[j].end, s.toks[j].end, " %s := %s;" % (", ".join(used), ", ".join(used)))], .94, "")


@rule("go")
def value_receiver(s: Site):
    """A method that changes its receiver but was given a copy of it."""
    for m in re.finditer(r"(?m)^func \((\w+) (\w+)\) (\w+)\(", s.text):
        line = s.text.count("\n", 0, m.start()) + 1
        sym = s.repo.units[s.rel].enclosing(line)
        body = "\n".join(s.text.split("\n")[line - 1:sym.end]) if sym else ""
        if re.search(r"\b%s\.\w+\s*(?:=[^=]|\+=|-=|\+\+|--|\*=)" % m.group(1), body):
            at = m.start(2)
            yield ("let %s change the original" % m.group(3), "%s works on a copy of its receiver, so the change is lost" % m.group(3), [(at, at, "*")], .93, "")


@rule("go")
def range_copy(s: Site):
    """``for _, x := range xs { x.f = ... }`` changes a copy of each element."""
    for m in re.finditer(r"for (_|\w+), (\w+) := range ([\w.]+) \{", s.text):
        line = s.text.count("\n", 0, m.start()) + 1
        if not s.first <= line <= s.last:
            continue
        k = next(k for k, t in enumerate(s.toks) if t.end == m.end())
        end = s.toks[s.pairs[k]].start if k in s.pairs else m.end()
        body, x, xs = s.text[m.end():end], m.group(2), m.group(3)
        if re.search(r"\b%s\.\w+\s*(?:=[^=]|\+=|-=|\+\+|--)" % x, body):
            i = m.group(1) if m.group(1) != "_" else "i"
            new = re.sub(r"(?<![\w.])%s\b" % x, "%s[%s]" % (xs, i), body)
            yield ("change the elements of %s" % xs, "the loop variable is a copy, so the change is lost", [(m.start(), end, "for %s := range %s {%s" % (i, xs, new))], .93, "")


# ---- Rust ----------------------------------------------------------------------------------------------------------------------------
@rule("rust")
def unsigned_underflow(s: Site):
    if "subtract with overflow" not in s.msgs:
        return
    lines = {x["line"] for f in s.failures for x in f.frames if x["file"] == s.rel} or set(range(s.first, s.last + 1))
    for k in s.on:
        if s.t(k) == "-" and s.toks[k].line in lines and k and (s.toks[k - 1].kind in ("id", "num") or s.t(k - 1) in (")", "]")):
            r = s.receiver(k) if s.t(k - 1) in (")", "]") or s.t(k - 2) == "." else k - 1
            e = k + 1
            while s.t(e + 1) in (".", "::", "(", "["):
                e = s.pairs[e + 1] if e + 1 in s.pairs else e + 2
            yield ("stop at zero", "an unsigned value cannot go below zero, so the subtraction panics",
                   [(*s.span(r, e), "%s.saturating_sub(%s)" % (s.src(r, k - 1), s.src(k + 1, e)))], .85, "")


@rule("rust")
def bytes_for_characters_rust(s: Site):
    if not re.search(r"[^\x00-\x7f]|char boundary", s.msgs + s.text):
        return
    for k, a, b in s.calls("len"):
        if b == a + 1:
            yield ("count characters", "len() of a string counts bytes, not characters", [(*s.span(k, b), "chars().count()")], .85, "")


@rule("rust")
def truncated_ratio(s: Site):
    for k in s.on:
        if s.t(k) == "as" and s.t(k + 1) in ("f64", "f32") and s.t(k - 1) == ")" and k - 1 in s.opener:
            o = s.opener[k - 1]
            cut = [j for j in range(o + 1, k - 1) if s.t(j) == "/"]
            if len(cut) == 1:
                f = s.t(k + 1)
                yield ("divide after converting", "the integer division already dropped the fraction before the conversion",
                       [(*s.span(o, k + 1), "(%s as %s / %s as %s)" % (s.src(o + 1, cut[0] - 1), f, s.src(cut[0] + 1, k - 2), f))], .93, "")


# ---- entry point -----------------------------------------------------------------------------------------------------------------------
def _go_import(text: str, name: str) -> str:
    if re.search(r'"%s"' % re.escape(name), text):
        return text
    m = re.search(r"(?m)^import \(\n", text)
    if m:
        return text[:m.end()] + '\t"%s"\n' % name + text[m.end():]
    m = re.search(r"(?m)^package \w+\n", text)
    return text[:m.end()] + '\nimport "%s"\n' % name + text[m.end():] if m else text


def fixes(repo: Any, rel: str, lines: Iterable[int], failures: Sequence[Any], lang: str) -> Iterator[Tuple[str, str, float, int, str, str]]:
    """(description, cause, weight, line, new text, rule) for the functions that contain ``lines``."""
    ranges = []
    for l in lines:
        sym = repo.units[rel].enclosing(l)
        r = (sym.line, sym.end) if sym else (l, l)
        if r not in ranges:
            ranges.append(r)
    seen = set()
    for a, b in ranges:
        s = Site(repo, rel, lang, a, b, failures)
        for langs, fn in RULES:
            if lang not in langs:
                continue
            try:
                found = list(fn(s))
            except (IndexError, KeyError, TypeError, ValueError, StopIteration, RuntimeError):
                continue
            for desc, cause, parts, w, needs in found:
                text = s.text
                for x, y, new in sorted(parts, key=lambda p: (p[0], p[1]), reverse=True):
                    text = text[:x] + new + text[y:]
                if needs and lang == "go":
                    text = _go_import(text, needs)
                if text != s.text and text not in seen and match_brackets(tokens(text, lang))[1] is None:
                    seen.add(text)
                    line = s.text.count("\n", 0, min(p[0] for p in parts)) + 1
                    yield "line %d: %s" % (line, desc), cause, w, line, text, fn.__name__
