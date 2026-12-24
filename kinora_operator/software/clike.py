"""Shared base of the adapters for brace languages: structural units, token-level edits, name repairs."""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .adapters import Adapter, Edit, Failure
from .lex import PAIR, Tok, match_brackets, split_args, tokens
from .model import Import, Symbol, Unit, protected
from .python_adapter import near

SWAPS = {"<": [("<=", 1.0), (">", .7), (">=", .4)], "<=": [("<", 1.0), (">=", .7), (">", .4)],
         ">": [(">=", 1.0), ("<", .7), ("<=", .4)], ">=": [(">", 1.0), ("<=", .7), ("<", .4)],
         "==": [("!=", .9), ("<", .5), (">", .5), (">=", .45), ("<=", .45)], "!=": [("==", .9), ("<", .25), (">", .25)],
         "===": [("!==", .9), ("<", .5), (">", .5), (">=", .45), ("<=", .45)], "!==": [("===", .9), ("<", .25), (">", .25)],
         "&&": [("||", .9)], "||": [("&&", .9), ("??", .3)], "??": [("||", .4)],
         "+": [("-", .9), ("*", .4)], "-": [("+", .9), ("*", .2), ("%", .2), ("/", .2)], "*": [("/", .5), ("+", .5)], "/": [("*", .6), ("%", .4)],
         "%": [("/", .6)], "+=": [("-=", .8), ("=", .4), ("*=", .4)], "-=": [("+=", .8), ("=", .3)],
         "*=": [("+=", .7)], "/=": [("*=", .7)], "++": [("--", .6)], "--": [("++", .6)],
         "&": [("|", .7)], "|": [("&", .7)], "<<": [(">>", .7)], ">>": [("<<", .7)]}
FAMILIES = [("min", "max"), ("Min", "Max"), ("floor", "ceil", "round"), ("Floor", "Ceil", "Round"), ("push", "unshift"),
            ("some", "every"), ("any", "all"), ("toUpperCase", "toLowerCase"), ("ToUpper", "ToLower"),
            ("to_uppercase", "to_lowercase"), ("startsWith", "endsWith"), ("HasPrefix", "HasSuffix"),
            ("starts_with", "ends_with"), ("indexOf", "lastIndexOf"), ("pop", "shift"), ("trimStart", "trimEnd", "trim"),
            ("filter", "map"), ("first", "last"), ("keys", "values", "entries"), ("splice", "slice"), ("find", "filter"),
            ("take", "skip"), ("is_positive", "is_negative")]
KEYWORDS = set("""if else for while do switch case default break continue return function class interface type enum struct
 fn func let const var new delete typeof instanceof in of void this super true false null undefined nil None Some Ok Err
 import export from as async await yield try catch finally throw static public private protected readonly extends
 implements package range go defer chan map select mod use pub impl trait where match loop mut ref move self Self crate
 string number boolean any unknown never int float64 bool error byte rune i32 i64 u32 u64 usize f32 f64 str String Vec
 get set""".split())


class CLike(Adapter):
    """Subclasses give ``unit_details`` for imports and declarations; everything else is shared."""
    lang = "javascript"

    # ---- understanding
    def unit(self, rel: str, text: str) -> Unit:
        toks = tokens(text, self.lang)
        pairs, bad = match_brackets(toks)
        u = Unit(rel, self.name, "structural", lines=text.count("\n") + 1)
        if bad:
            u.error = {"msg": bad[0], "line": bad[1]}
        for k, t in enumerate(toks):
            if t.kind == "id" and k + 1 < len(toks) and toks[k + 1].text == "(" and t.text not in KEYWORDS and not (
                    k and toks[k - 1].text in ("function", "func", "fn")):
                u.calls.append((t.text, t.line))
        self.unit_details(u, text, toks, pairs)
        return u

    def unit_details(self, u: Unit, text: str, toks: List[Tok], pairs: Dict[int, int]) -> None:
        raise NotImplementedError

    @staticmethod
    def params(toks: List[Tok], a: int, b: int) -> List[str]:
        out = []
        for s, e in split_args(toks, a, b):
            ids = [t.text for t in toks[s:e] if t.kind == "id" and t.text not in ("mut", "readonly", "private", "public")]
            if ids:
                out.append(ids[0])
        return out

    @staticmethod
    def body_end(toks: List[Tok], pairs: Dict[int, int], k: int) -> Tuple[Optional[int], int]:
        """(token index of the body's opening brace, last line) of a declaration whose header starts at k."""
        while k < len(toks) and toks[k].text not in ("{", ";"):
            k = pairs.get(k, k) + 1 if toks[k].text in ("(", "[") else k + 1
        if k < len(toks) and toks[k].text == "{" and k in pairs:
            return k, toks[pairs[k]].line
        return None, toks[min(k, len(toks) - 1)].line if toks else 0

    # ---- edits
    def _tokens(self, repo, rel: str) -> List[Tok]:
        return tokens(repo.text(rel), self.lang)

    def scope_names(self, repo, rel: str, line: int) -> List[str]:
        """Value names used in the enclosing function (locals, parameters), most local first."""
        sym = repo.units[rel].enclosing(line)
        toks = self._tokens(repo, rel)
        if sym:
            toks = [t for t in toks if sym.line <= t.line <= sym.end]
        out = list(sym.params) if sym else []
        for k, t in enumerate(toks):
            if t.kind != "id" or t.text in KEYWORDS or t.text in out:
                continue
            prev, nxt = toks[k - 1].text if k else "", toks[k + 1].text if k + 1 < len(toks) else ""
            if prev in (".", "?.", "::") or nxt in ("(", ":", "::", "!"):
                continue
            if prev in ("let", "const", "var", "mut", ",", "for", "|") or nxt in (":=", ",", "in", "of", "="):
                out.append(t.text)
        return out

    def mutants(self, repo, rel: str, line: int) -> List[Edit]:
        text, toks = repo.text(rel), self._tokens(repo, rel)
        pairs, _ = match_brackets(toks)
        frozen = self.frozen_region(text)
        out: List[Edit] = []
        seen: Set[str] = {text}
        names = self.scope_names(repo, rel, line)
        sym = repo.units[rel].enclosing(line)
        ints = sorted({t.text for t in toks if t.kind == "num" and t.text.isdigit() and sym and sym.line <= t.line <= sym.end})
        opener = {v: k for k, v in pairs.items()}
        near_by = [k for k, t in enumerate(toks) if sym and sym.line < t.line <= sym.end and abs(t.line - line) < 12 and t.kind == "id"
                   and k + 3 < len(toks) and (k == 0 or toks[k - 1].text not in (".", "?.", "::"))]
        shapes = [(k, k + 2) for k in near_by if toks[k + 1].text == "." and toks[k + 2].text in ("length", "size")] + \
                 [(k, pairs[k + 1]) for k in near_by if toks[k + 1].text == "(" and k + 1 in pairs and 1 < pairs[k + 1] - k - 1 < 8
                  and toks[k].text not in KEYWORDS]
        reuse = list(dict.fromkeys(text[toks[a].start:toks[b].end] for a, b in shapes))[:6]

        def add(desc, a, b, new, w):
            t = text[:a] + new + text[b:]
            if t in seen or (frozen and frozen not in t):
                return
            seen.add(t)
            out.append(Edit("line %d: %s: %s -> %s" % (line, desc, " ".join(text[a:b].split())[:60],
                                                       " ".join(new.split())[:60]), {rel: t}, "mutation", w, (rel, line)))

        def operand(k, step):
            """Bounds of the operand next to operator token k, at the same bracket depth."""
            stop = {"&&", "||", "?", ":", ";", ",", "=", "=>", ":=", "+=", "-=", "return", "{", "}", "if", "while"}
            j = k + step
            while 0 <= j < len(toks):
                t = toks[j]
                if t.text in stop:
                    break
                if step > 0 and j in pairs:
                    j = pairs[j]
                elif step < 0 and j in opener:
                    j = opener[j]
                elif t.text in PAIR or t.text in PAIR.values():
                    break
                j += step
            return j - step
        on = [k for k, t in enumerate(toks) if t.line == line]
        for k in on:
            t = toks[k]
            prev, nxt = toks[k - 1] if k else None, toks[k + 1] if k + 1 < len(toks) else None
            binary = prev is not None and (prev.kind != "op" or prev.text in (")", "]")) and prev.text not in KEYWORDS - {
                "this", "self", "true", "false", "null", "undefined"}
            if t.kind == "op" and t.text in SWAPS and (binary or t.text in ("++", "--")):
                generic = t.text in ("<", ">") and nxt is not None and not (text[t.start - 1:t.start] == " " and
                                                                          text[t.end:t.end + 1] == " ")
                if not generic:
                    for new, w in SWAPS[t.text]:
                        if new != "??" or self.lang in ("javascript", "typescript"):
                            add("operator", t.start, t.end, new, w)
                if t.text in ("&&", "||"):
                    a, b = operand(k, -1), operand(k, 1)
                    if a <= k <= b and a >= 0 and b < len(toks):
                        add("drop condition", toks[a].start, toks[k + 1].start, "", .6)
                        add("drop condition", toks[k - 1].end, toks[b].end, "", .6)
                if t.text in ("+", "-") and nxt is not None and nxt.kind == "num":
                    add("drop term", prev.end, nxt.end, "", .55)
                if t.text == "-" and prev.kind == "id" and nxt is not None and nxt.kind == "id":
                    add("swap operands", prev.start, nxt.end, "%s - %s" % (nxt.text, prev.text), .45)
                wrap = {"javascript": "Math.abs(%s)", "typescript": "Math.abs(%s)", "rust": "(%s).abs()"}.get(
                    self.lang, "math.Abs(%s)" if self.lang == "go" and '"math"' in text else None)
                if t.text == "-" and wrap:
                    a, b = operand(k, -1), operand(k, 1)
                    if 0 <= a < k < b < len(toks):
                        add("absolute difference", toks[a].start, toks[b].end, wrap % text[toks[a].start:toks[b].end], .5)
            elif t.kind == "op" and t.text in ("..", "..=") and self.lang == "rust" and nxt is not None and nxt.text not in ("]", "{", ")"):
                add("range", t.start, t.end, "..=" if t.text == ".." else "..", .65)
            elif t.kind == "op" and t.text == "!" and nxt is not None and not binary:
                add("remove '!'", t.start, t.end, "", .9)
            elif t.kind == "num" and re.fullmatch(r"\d+", t.text):
                v = int(t.text)
                for new, w in [(v + 1, .8), (v - 1, .8), (0, .45), (1, .45), (2, .35)] + [(int(x), .3) for x in ints[:8]]:
                    if new >= 0:
                        add("constant", t.start, t.end, str(new), w)
            elif t.kind == "str" and len(t.text) < 40 and t.text[0] in "'\"" and not (prev is not None and prev.text in ("from", "import")):
                near = [x.text for x in toks if x.kind == "str" and sym and sym.line <= x.line <= sym.end and len(x.text) < 40
                        and x.text[0] == t.text[0] and x.text != t.text]
                digit = {"0": "1", "1": "0"}.get(t.text[1:-1])
                if digit:
                    add("string", t.start, t.end, t.text[0] + digit + t.text[0], .5)
                for new in list(dict.fromkeys(near))[:6] + [t.text[0] + (" " if len(t.text) == 2 else "") + t.text[0]]:
                    add("string", t.start, t.end, new, .3)
            elif t.kind == "id" and t.text in ("true", "false"):
                add("constant", t.start, t.end, "false" if t.text == "true" else "true", .9)
            elif t.kind == "id" and t.text in ("continue", "break"):
                add("jump", t.start, t.end, "break" if t.text == "continue" else "continue", .55)
            elif t.kind == "id" and nxt is not None and nxt.text == "(":
                for fam in FAMILIES:
                    if t.text in fam:
                        for x in fam:
                            if x != t.text:
                                add("function", t.start, t.end, x, .8 if len(fam) == 2 else .55)
                if prev is not None and prev.text == "." and k > 1 and toks[k - 2].kind == "id" and pairs.get(k + 1) == k + 3 and \
                        toks[k + 2].kind == "id" and (k < 3 or toks[k - 3].text not in (".", "?.")):
                    add("swap receiver and argument", toks[k - 2].start, toks[k + 3].end, "%s.%s(%s)" % (
                        toks[k + 2].text, t.text, toks[k - 2].text), .5)
                if k + 1 in pairs:
                    args = split_args(toks, k + 1, pairs[k + 1])
                    for (a, b), (c, d) in zip(args, args[1:]):
                        if a < b and c < d:
                            A, C = text[toks[a].start:toks[b - 1].end], text[toks[c].start:toks[d - 1].end]
                            add("swap arguments", toks[a].start, toks[d - 1].end,
                                C + text[toks[b - 1].end:toks[c].start] + A, .55)
            elif t.kind == "id" and t.text in names and not (prev is not None and prev.text in (
                    ".", "?.", "::", "let", "const", "var", "mut")) and not (nxt is not None and nxt.text in (":=", ":")):
                for x in [x for x in names if x != t.text][:9]:
                    add("variable", t.start, t.end, x, .5)
                same = [q for q in on if toks[q].text == t.text and toks[q].kind == "id" and toks[q - 1].text not in (".", "?.", "::")]
                if len(same) > 1 and same[0] == k:                 # x = append(x, i): the same slip twice on a line
                    for x in [x for x in names if x != t.text][:9]:
                        part = text[t.start:toks[same[-1]].end]
                        for q in reversed(same):
                            part = part[:toks[q].start - t.start] + x + part[toks[q].end - t.start:]
                        add("variable on the whole line", t.start, toks[same[-1]].end, part, .3)
                if prev is not None and (prev.kind == "op" or prev.text == "return") and not (
                        nxt is not None and nxt.text in (".", "?.", "[", "=", "++", "--", "+=", "-=", "::")):
                    for x in reuse:                                # the right expression is often written nearby
                        if t.text not in re.findall(r"\w+", x):
                            add("expression", t.start, t.end, x, .28)
            if t.kind == "op" and t.text == "[" and k in pairs and prev is not None and prev.kind == "id" and pairs[k] > k + 1:
                a, b = toks[k + 1].start, toks[pairs[k] - 1].end
                add("index", a, b, text[a:b] + " + 1", .35)
                add("index", a, b, text[a:b] + " - 1", .35)
        # conditions and whole statements
        for k in on:
            t = toks[k]
            if t.text in ("if", "while") and k + 1 < len(toks):
                if toks[k + 1].text == "(" and k + 1 in pairs:
                    a, b = toks[k + 1].end, toks[pairs[k + 1]].start
                    add("negate condition", a, b, "!(%s)" % text[a:b], .5)
                elif self.lang in ("go", "rust"):
                    body, _ = self.body_end(toks, pairs, k + 1)
                    if body and ";" not in [x.text for x in toks[k:body]] and "let" not in [x.text for x in toks[k:body]]:
                        a, b = toks[k + 1].start, toks[body - 1].end
                        add("negate condition", a, b, "!(%s)" % text[a:b], .5)
            if t.text == "return" and k + 1 < len(toks) and toks[k + 1].line == line and toks[k + 1].text not in (";", "}"):
                e = k + 1
                while e < len(toks) and toks[e].line == line and toks[e].text not in (";", "}"):
                    e = pairs.get(e, e) + 1
                a, b = toks[k + 1].start, toks[e - 1].end
                add("off by one", a, b, text[a:b] + " + 1", .35)
                add("off by one", a, b, text[a:b] + " - 1", .35)
        ls = text.split("\n")
        s = ls[line - 1]
        if on and re.match(r"\s*[\w.$\[\]]+(\(.*\)|\s*([-+*/]?=|\+\+|--)[^=>].*|\+\+|--);?\s*$", s):
            a = sum(len(x) + 1 for x in ls[:line - 1])
            add("remove statement", a + len(s) - len(s.lstrip()), a + len(s), "", .35)
            if re.match(r"\s*[\w.$]+\(.*\);?\s*$", s):
                add("return the result", a + len(s) - len(s.lstrip()), a + len(s), "return " + s.strip(), .3)
        return out

    def replace_at(self, repo, rel: str, line: int, old: str, new: str, col: int = 0) -> Optional[str]:
        """Replace the identifier ``old`` on a line (at a column when the compiler gave one)."""
        text = repo.text(rel)
        hits = [t for t in self._tokens(repo, rel) if t.kind == "id" and t.text == old and t.line == line]
        if col and len(hits) > 1:
            start = text.rfind("\n", 0, hits[0].start) + 1
            hits = sorted(hits, key=lambda t: abs(t.start - start + 1 - col))[:1]
        for t in reversed(hits):
            text = text[:t.start] + new + text[t.end:]
        return text if hits else None

    def rename(self, repo, old: str, new: str, files: Iterable[str]) -> Dict[str, str]:
        out = {}
        for rel in files:
            text, frozen = repo.text_or_empty(rel), self.frozen_region(repo.text_or_empty(rel))
            hits = [t for t in tokens(text, self.lang) if t.kind == "id" and t.text == old]
            for t in reversed(hits):
                if not (frozen and frozen in repo.text(rel) and t.start >= repo.text(rel).index(frozen)):
                    text = text[:t.start] + new + text[t.end:]
            if hits and text != repo.text(rel):
                out[rel] = text
        return out

    def editable(self, repo) -> List[str]:
        return [p for p, u in repo.units.items() if u.language == self.name and not protected(p)]

    def bracket_fixes(self, repo, rel: str, line: int) -> List[Edit]:
        """An unclosed or surplus bracket: try the line it was reported on and the one its bracket opened on."""
        text = repo.text(rel)
        toks = tokens(text, self.lang)
        _, bad = match_brackets(toks)
        if not bad:
            return []
        ls, out = text.split("\n"), []

        def put(i, new, desc, w):
            t = "\n".join(ls[:i] + [new] + ls[i + 1:])
            if match_brackets(tokens(t, self.lang))[1] is None:
                out.append(Edit(desc, {rel: t}, "evidence", w, (rel, i + 1)))
        for i in list(dict.fromkeys([bad[1] - 1, line - 1, bad[1] - 2, line - 2] + list(range(len(ls))[:400]))):
            if not 0 <= i < len(ls) or not ls[i].strip():
                continue
            s = ls[i].rstrip()
            w = 1.0 if i in (bad[1] - 1, line - 1) else .5
            for c in ")]}":
                tail = re.search(r"[;,{]*\s*(?:=>\s*)?\{?$", s)
                cut = tail.start() if tail else len(s)
                put(i, s[:cut] + c + s[cut:], "insert %r at line %d" % (c, i + 1), w)
                if cut != len(s):
                    put(i, s + c, "insert %r at line %d" % (c, i + 1), w - .1)
                j = s.rfind(c)
                if j >= 0:
                    put(i, s[:j] + s[j + 1:], "remove surplus %r at line %d" % (c, i + 1), w - .2)
            if len(out) > 12:
                break
        if text.rstrip() and bad[0].startswith("unclosed '{'"):
            t = text.rstrip("\n") + "\n}\n"
            if match_brackets(tokens(t, self.lang))[1] is None:
                out.append(Edit("close the block at the end of the file", {rel: t}, "evidence", .6, (rel, len(ls))))
        return out

    def literal_edits(self, repo, failure: Failure) -> List[Edit]:
        """Expected and actual text differ in one word that the source spells out in a string."""
        unq = lambda s: s.strip().strip("'\"`")
        if not failure.expected or not failure.actual:
            return []
        a, e = unq(failure.actual), unq(failure.expected)
        x, y = re.findall(r"\w+|\W+", a), re.findall(r"\w+|\W+", e)
        d = [(p, q) for p, q in zip(x, y) if p != q] if len(x) == len(y) else []
        out = []
        for old, new in [(a, e)] + (d if len(d) == 1 else []):
            if len(old) < 2 or re.fullmatch(r"[\d.]+|true|false", old):
                continue
            for rel in self.editable(repo):
                text = repo.text(rel)
                for t in tokens(text, self.lang):
                    if t.kind == "str" and t.text.count(old) == 1:
                        out.append(Edit("text %r -> %r" % (old[:40], new[:40]), {
                            rel: text[:t.start] + t.text.replace(old, new) + text[t.end:]}, "expected-value", .85,
                            (rel, t.line)))
        return out

    def name_edits(self, repo, failure: Failure, name: str, file: str, line: int, pool: Iterable[str], w: float = .92,
                   col: int = 0) -> List[Edit]:
        out = []
        for n in near(name, pool):
            t = self.replace_at(repo, file, line, name, n, col)
            if t and not protected(file):
                out.append(Edit("use %s instead of %s" % (n, name), {file: t}, "evidence", w, (file, line)))
                ch = self.rename(repo, name, n, self.editable(repo))
                if len(ch) > 1 or ch.get(file) != t:
                    out.append(Edit("use %s instead of %s in %d file(s)" % (n, name, len(ch)), ch, "evidence", w - .02,
                                    (file, line)))
        return out
