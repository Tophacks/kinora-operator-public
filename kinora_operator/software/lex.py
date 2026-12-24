"""Tokenizer and bracket structure for C-like languages (JavaScript, TypeScript, Go, Rust, ...).

Not a full parser: it recognises strings, templates, comments, regular-expression literals, numbers, names and
operators exactly enough to change one token without touching a string or a comment, and to find the extent of
functions and classes by matching brackets. Units built from it are labelled ``structural``, not ``ast``.
"""
from __future__ import annotations

import re
from typing import Dict, List, NamedTuple, Optional, Tuple


class Tok(NamedTuple):
    kind: str           # id, num, str, regex, op
    text: str
    start: int
    end: int
    line: int


OPS = sorted(["===", "!==", ">>>=", ">>>", "<<=", ">>=", "**=", "&&=", "||=", "??=", "...", "..=", "=>", "->", "::",
              ":=", "<-", "==", "!=", "<=", ">=", "&&", "||", "??", "?.", "++", "--", "+=", "-=", "*=", "/=", "%=",
              "&=", "|=", "^=", "&^", "<<", ">>", "**", ".."], key=len, reverse=True)
_NUM = re.compile(r"0[xXbBoO][\da-fA-F_]+n?|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?(?:[iu](?:8|16|32|64|128|size)|f32|f64|n)?|\.\d+")
_ID = re.compile(r"[A-Za-z_$][\w$]*")
_REGEX = re.compile(r"/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*")
REGEX_BEFORE = {"(", ",", "=", ":", "[", "!", "&&", "||", "?", "{", "}", ";", "=>", "+", "==", "===", "!=", "!==", "??"}
REGEX_WORDS = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do", "await"}


def _template_end(text: str, i: int) -> int:
    """Index after the closing backtick of a JS template that opens at ``i`` (handles nested ``${}``)."""
    i += 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "`":
            return i + 1
        elif c == "$" and text[i + 1:i + 2] == "{":
            depth, i = 1, i + 2
            while i < len(text) and depth:
                if text[i] == "`":
                    i = _template_end(text, i)
                    continue
                depth += (text[i] == "{") - (text[i] == "}")
                i += 1
        else:
            i += 1
    return i


def tokens(text: str, lang: str = "javascript") -> List[Tok]:
    out: List[Tok] = []
    i, line, n = 0, 1, len(text)
    js = lang in ("javascript", "typescript")

    def add(kind: str, end: int) -> None:
        nonlocal i, line
        out.append(Tok(kind, text[i:end], i, end, line))
        line += text.count("\n", i, end)
        i = end
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif c.isspace():
            i += 1
        elif text.startswith("//", i) or (c == "#" and text.startswith("#!", i) and i == 0):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            line += text.count("\n", i, j)
            i = j
        elif c == "`":
            end = _template_end(text, i) if js else text.find("`", i + 1) + 1
            add("str", end if end > i else n)
        elif c == "'" and lang == "rust" and not re.match(r"'(?:\\.[^']*|[^'\\])'", text[i:i + 12]):
            m = _ID.match(text, i + 1)                          # a lifetime
            add("op", m.end() if m else i + 1)
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and (text[j] != "\n" or lang == "rust"):
                j += 2 if text[j] == "\\" else 1
            add("str", min(n, j + 1))
        elif _ID.match(c):
            add("id", _ID.match(text, i).end())
        elif c.isdigit() or (c == "." and text[i + 1:i + 2].isdigit()):
            m = _NUM.match(text, i)
            end = m.end()
            if text[i:end].endswith(".") or (text.startswith("..", end - 1) and "." in text[i:end]):
                end = i + text[i:end].index(".")
            add("num", end)
        else:
            if c == "/" and js and (not out or out[-1].text in REGEX_BEFORE or out[-1].text in REGEX_WORDS):
                m = _REGEX.match(text, i)
                if m:
                    add("regex", m.end())
                    continue
            op = next((o for o in OPS if text.startswith(o, i)), c)
            add("op", i + len(op))
    return out


PAIR = {"(": ")", "[": "]", "{": "}"}


def match_brackets(toks: List[Tok]) -> Tuple[Dict[int, int], Optional[Tuple[str, int]]]:
    """Map of opening to closing token index, and the first imbalance as (message, line)."""
    stack: List[int] = []
    pairs: Dict[int, int] = {}
    for k, t in enumerate(toks):
        if t.kind != "op":
            continue
        if t.text in PAIR:
            stack.append(k)
        elif t.text in PAIR.values():
            if not stack or PAIR[toks[stack[-1]].text] != t.text:
                return pairs, ("unexpected %r" % t.text, t.line)
            pairs[stack.pop()] = k
    if stack:
        return pairs, ("unclosed %r" % toks[stack[-1]].text, toks[stack[-1]].line)
    return pairs, None


def split_args(toks: List[Tok], a: int, b: int) -> List[Tuple[int, int]]:
    """Token ranges [start, end) of the comma-separated parts strictly between tokens ``a`` and ``b``."""
    parts, depth, start = [], 0, a + 1
    for k in range(a + 1, b):
        t = toks[k]
        if t.kind == "op":
            depth += (t.text in PAIR) - (t.text in PAIR.values())
            if t.text == "," and depth == 0:
                parts.append((start, k))
                start = k + 1
    if start < b:
        parts.append((start, b))
    return parts
