"""Reading an objective: ordered parts, constraints, acceptance criteria, and what cannot be understood.

Deterministic and conservative. A sentence is split only where every piece still names something to do. A constraint
that Operator cannot enforce is never dropped silently: it becomes a question for the owner before work starts.
Constraints only ever narrow what a session may do.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence

from . import constraints as C

ACTION = re.compile(r"(?i)\b(?:(?:repair|fix|build|install|check|confirm|discover|scan|find|start|test)(?:ing)?|"
                    r"mak(?:e|ing)|get(?:ting)?|verify(?:ing)?|diagnos(?:e|ing)|run(?:ning)?|resolv(?:e|ing)|"
                    r"solv(?:e|ing)|configur(?:e|ing)|set(?:ting)? up|updat(?:e|ing)|why)\b")
QUOTED = re.compile(r"\"[^\"]*\"|'[^'\s][^']*'|`[^`]*`")
THEN = re.compile(r"(?i)\s*(?:[;.,]\s*|\s)(?:and\s+)?(?:then|after that|afterwards|next|finally)[,\s]+|\s*;\s*|\n+")
NUMBERED = re.compile(r"(?m)(?:^|\s)\(?\d{1,2}[.)]\s+")
AFTER_FIRST = re.compile(r"(?i)^\s*(?:after|once)\s+(.+?),\s*(.+)$", re.S)
AFTER_LAST = re.compile(r"(?i)^(.+?)\s+(?:after|once)\s+(.+)$", re.S)
BEFORE = re.compile(r"(?i)^(.+?)\s+before\s+(.+)$", re.S)

ACCEPT = re.compile(r"(?i)\b(?:until|so that|such that|make sure(?: that)?|ensure(?: that)?|verify that|confirm that)\s+"
                    r"((?:[^.;\n]|\.(?=\w))+)")
# asked for, but nothing a session can do and check by itself: never to be reported as done
BEYOND = re.compile(
    r"(?i)^(?:(?:please|also|and|then|now|next|finally|kindly|to|you should|you must|can you|could you|would you|i want you to|"
    r"i need you to|i'd like you to|let's|go(?: ahead)? and|try to|help me(?: to)?)\s+)*((?:add|implement|create|write|refactor|rewrite|"
    r"redesign|optimi[sz]e|speed up|migrate|port|upgrade|convert|translate|document|rename|deploy|publish|release|push|merge|commit|"
    r"send|e-?mail|delete|remove|clean(?: up)?|tidy(?: up)?|moderni[sz]e|improve|extend|design|generate|train|increase|reduce|"
    r"simplify|replace|move|split|enable|disable|switch|integrate|support|develop|invent|automate|back up|encrypt|secure|harden|"
    r"polish|style|restyle|review|bump|tag|lint|format|cache|monitor|scale|containeri[sz]e|dockeri[sz]e|buy|order|call|book)\b(?!\s+(?:sure|it work)).*|"
    r"make\s+.{0,80}?\b(?:faster|quicker|better|smaller|nicer|prettier|cleaner|safer|responsive|secure|scalable|beautiful|modern|"
    r"readable|accessible|compatible|robust|(?:more|less) \w+)\b.*)$", re.S)
INTERMITTENT = re.compile(r"(?i)\b(?:now and then|sometimes|occasional(?:ly)?|intermittent(?:ly)?|flak(?:y|ey|iness)|sporadic(?:ally)?|"
                          r"random(?:ly)?|from time to time|every (?:few|other|now and then)|once in a while|not always|unreliabl[ey])\b")


@dataclass
class Objective:
    text: str
    parts: List[str] = field(default_factory=list)            # in order; each may start when the one before is done
    ordered: bool = False
    protected: List[str] = field(default_factory=list)        # globs that must stay unchanged; "!glob" lifts one
    read_only: bool = False                                   # nothing may be changed at all
    no_install: bool = False
    exclude: List[str] = field(default_factory=list)          # projects and folders to leave out
    only: List[str] = field(default_factory=list)             # projects the work is limited to
    documents: List[str] = field(default_factory=list)        # files the owner says to follow
    max_minutes: float = 0.0
    acceptance: List[Dict[str, Any]] = field(default_factory=list)
    unenforceable: List[str] = field(default_factory=list)    # stated constraints Operator has no way to guarantee
    unknown: List[str] = field(default_factory=list)          # clauses that make no sense as an order or a fault
    beyond: List[str] = field(default_factory=list)           # work asked for that a session cannot do and check
    intermittent: bool = False                                # the fault comes and goes: one passing run proves nothing
    rest: str = ""                                            # the text without its constraints

    def constraints(self) -> Dict[str, Any]:
        """Only what the owner actually asked for; empty when there is nothing."""
        out: Dict[str, Any] = {}
        for k in ("protected", "read_only", "no_install", "exclude", "only", "documents", "max_minutes", "unenforceable"):
            if getattr(self, k):
                out[k] = getattr(self, k)
        return out


def bare(part: str, names: Sequence[str] = ()) -> str:
    """What a part asks for, without its constraints and acceptance criteria."""
    return ACCEPT.sub(" ", C.read(part, names).rest)


def _split(text: str, names: Sequence[str] = ()) -> List[str]:
    """Ordered parts. Quoted text (paths) is never cut. "Fix shop, then api" repeats the verb if ``api`` is one of the
    known ``names``."""
    held: List[str] = []

    def hold(m: "re.Match[str]") -> str:
        held.append(m.group(0))
        return "\x00%d\x00" % (len(held) - 1)
    body = QUOTED.sub(hold, text)
    if len(NUMBERED.findall(body)) >= 2:
        raw = [p for p in NUMBERED.split(body) if p.strip()]
    else:
        raw = [p for p in THEN.split(body) if p and p.strip()]
    pieces: List[str] = []
    for p in raw:
        m = AFTER_FIRST.match(p)
        if m and ACTION.search(m.group(1)) and ACTION.search(m.group(2)):
            pieces += [m.group(1), m.group(2)]
            continue
        m = BEFORE.match(p)
        if m and ACTION.search(m.group(1)) and ACTION.search(m.group(2)):
            pieces += [m.group(1), m.group(2)]
            continue
        m = AFTER_LAST.match(p)
        if m and ACTION.search(m.group(1)) and ACTION.search(m.group(2)):
            pieces += [m.group(2), m.group(1)]
            continue
        pieces.append(p)
    out: List[str] = []
    for p in pieces:
        core = bare(p, names)
        verb = ACTION.search(out[-1]) if out else None
        if verb and not ACTION.search(core) and len(core.split()) <= 4 and any(
                re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(n), core, re.I) for n in names):
            out.append("%s %s" % (verb.group(0), p.strip()))
        elif out and not ACTION.search(core) and not BEYOND.match(core.strip()):
            out[-1] += "; " + p.strip()                       # a condition or a remark, not a step of its own
        else:
            out.append(p.strip())
    if len(out) > 1 and not ACTION.search(bare(out[0], names)) and not BEYOND.match(bare(out[0], names).strip()):
        out[1] = out[0] + "; " + out[1]
        out.pop(0)
    return [re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], p) for p in out]


def parse(text: str, names: Sequence[str] = ()) -> Objective:
    text = (text or "").strip()
    o = Objective(text)
    o.parts = _split(text, names) or [text]
    o.ordered = len(o.parts) > 1
    r = C.read(text, names)
    for k in ("protected", "read_only", "no_install", "exclude", "only", "documents", "max_minutes", "rest"):
        setattr(o, k, getattr(r, k))
    o.unenforceable = r.unclear
    o.intermittent = bool(INTERMITTENT.search(text))
    o.beyond = _beyond(o.rest)
    o.unknown = [u for u in r.unknown if not any(u in b or b in u for b in o.beyond)]
    for m in ACCEPT.finditer(o.rest):
        o.acceptance += _criteria(m.group(1).strip())
    return o


def _beyond(text: str) -> List[str]:
    """Clauses that ask for something other than finding, repairing and checking."""
    text = ACCEPT.sub(" ", text)
    clauses = re.split(r"(?i)(?:[;,]|[.!?](?!\w)|\n|\b(?:and|but|then)\b)\s*", text)
    return [m.group(1).strip() for m in (BEYOND.match(c.strip()) for c in clauses) if m]


def _criteria(text: str) -> List[Dict[str, Any]]:
    """Acceptance criteria. ``kind`` "text" means Operator has no mechanical check for it and must say so."""
    out: List[Dict[str, Any]] = []
    for c in re.split(r"\s*(?:,\s*(?:and\s+)?|\band\b)\s*", text):
        c = c.strip()
        if not c:
            continue
        port = re.search(r"(?i)\bport\s+(\d{2,5})\b", c)
        exists = re.search(r"(?i)([\w./\\-]+\.\w+)[\"'`]?\s+(?:exists|is (?:created|written|generated))", c)
        if port:
            out.append({"kind": "port", "port": int(port.group(1)), "text": c})
        elif exists:
            out.append({"kind": "file", "path": exists.group(1).replace("\\", "/"), "text": c})
        elif re.search(r"(?i)\b(?:tests?|checks?|builds?|suite)\b.*\b(?:pass|passes|succeed|green|work)|\bwork(?:s|ing)?\b|"
                       r"\b(?:builds|starts|compiles)\b", c):
            out.append({"kind": "project", "text": c})        # the project's own check, run by the confirm step
        else:
            out.append({"kind": "text", "text": c})
    return out


def graph_problems(tasks: Sequence[Any]) -> Dict[str, str]:
    """Subtask id -> why it can never become ready: a prerequisite that does not exist, or a circular dependency."""
    ids = {t.id for t in tasks}
    out: Dict[str, str] = {}
    for t in tasks:
        missing = [n for n in t.needs if n not in ids]
        if missing:
            out[t.id] = "it needs a step that is not in the plan (%s)" % ", ".join(missing)
    done: set = set(out)
    pending = {t.id: [n for n in t.needs if n in ids] for t in tasks if t.id not in out}
    progress = True
    while progress:
        ready = [i for i, needs in pending.items() if all(n in done for n in needs)]
        progress = bool(ready)
        for i in ready:
            done.add(i)
            del pending[i]
    title = {t.id: t.title for t in tasks}
    for i, needs in pending.items():
        out[i] = "circular dependency with " + ", ".join("“%s”" % title[n] for n in needs if n in pending)
    return out
