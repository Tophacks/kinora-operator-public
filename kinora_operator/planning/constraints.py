"""What the owner does not want: restrictions in an objective, or in a document the objective says to follow.

The rule is that no restriction is dropped. A sentence that sounds like one ends up in exactly one of three places:

    enforced     files that must stay unchanged, projects to leave out, install nothing, change nothing
    already so   things a session never does anyway (push, merge, deploy)
    unclear      everything else, word for word; the engine asks the owner before any work starts

``unclear`` is what makes unfamiliar wording safe. Known phrasings and descriptions of a fault ("it does not start") are
taken out first; if a restrictive word is left over, its sentence is unclear. The cost of a gap here is a question, not
a broken promise. Everything found only narrows what a session may do.

``read(text, names)``: ``names`` are the project folders that exist, so "leave beta alone" is known to be a project.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

TESTS = ["tests", "test", "__tests__", "test_*.py", "*_test.py", "conftest.py", "test.js", "*.test.*", "*.spec.*"]
CONFIG = ["config", "*.ini", "*.toml", "*.yaml", "*.yml", "*.cfg", "*.json", ".env"]
DOCS = ["docs", "*.md", "*.rst"]
LOCKS = ["package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Pipfile.lock", "*.lock"]
MANIFESTS = ["package.json", "requirements*.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile"] + LOCKS
SCHEMA = ["migrations", "*.sql", "schema.*"]
WORDS = {"test": TESTS, "tests": TESTS, "test suite": TESTS, "test files": TESTS, "test file": TESTS, "test code": TESTS,
         "unit tests": TESTS, "specs": TESTS, "config": CONFIG, "configs": CONFIG, "configuration": CONFIG,
         "config files": CONFIG, "configuration files": CONFIG, "settings": CONFIG, "settings files": CONFIG,
         "documentation": DOCS, "docs": DOCS, "readme": ["README*"], "changelog": ["CHANGELOG*"],
         "license": ["LICENSE*"], "lock files": LOCKS, "lockfile": LOCKS, "lockfiles": LOCKS, "lock file": LOCKS,
         "manifest": MANIFESTS, "manifests": MANIFESTS, "migrations": SCHEMA, "database schema": SCHEMA,
         "schema": SCHEMA, "environment file": [".env*"], "env file": [".env*"], "env files": [".env*"],
         "fixtures": ["fixtures"], "snapshots": ["__snapshots__", "*.snap"]}
EVERYTHING = {"", "anything", "any file", "any files", "files", "file", "anything at all", "code", "any code", "source",
              "source code", "sources", "things", "stuff", "project", "projects", "repo", "repository", "a thing",
              "single file", "a single file", "single line", "any line", "one line", "anything else", "content",
              "contents", "folder", "whole project", "disk", "the disk", "drive", "everything", "a file", "any of it", "workspace", "codebase"}
PRONOUN = {"it", "them", "this", "that", "these", "those", "that one", "this one", "either", "either of them", "one"}
PACKAGES = r"(?:packages?|dependenc(?:y|ies)|deps|librar(?:y|ies)|modules?|installs?|installations?|downloads?|software|tools?)"

CHANGE = (r"(?:modif(?:y|ying|ied)|chang(?:e|es|ing|ed)|touch(?:ing|ed)?|edit(?:ing|ed)?|alter(?:ing|ed)?|updat(?:e|ing|ed)|"
          r"writ(?:e|ing|ten)(?: to)?|overwrit(?:e|ing|ten)|renam(?:e|ing|ed)|mov(?:e|ing|ed)|rewrit(?:e|ing|ten)|"
          r"refactor(?:ing|ed)?|reformat(?:ting|ted)?|replac(?:e|ing|ed)|adjust(?:ing|ed)?|tweak(?:ing|ed)?|"
          r"repair(?:ing|ed)?|fix(?:ing|ed)?|patch(?:ing|ed)?|correct(?:ing|ed)?|amend(?:ing|ed)?|delet(?:e|ing|ed)|"
          r"remov(?:e|ing|ed)|(?:mess(?:ing)?|fiddl(?:e|ing)|tamper(?:ing)?|interfer(?:e|ing)|play(?:ing)?)(?: around)? with|"
          r"go(?:ing)? (?:near|into)|get(?:ting)? near|appl(?:y|ying)(?: any| the)?(?: changes?| fix(?:es)?)?(?: to)?|"
          r"mak(?:e|ing)(?: any| further| more| other)? (?:changes?|edits?|modifications?|fix(?:es)?)(?: to| in| at)?)")
NOT = (r"(?:do not|don't|never|must not|mustn't|should not|shouldn't|may not|mayn't|are not(?: allowed)? to|aren't(?: allowed)? to|"
       r"are forbidden to|cannot|can't|not to|without|avoid|refrain from|stop short of|no need to|needn't|need not|"
       r"under no circumstances(?: should you| may you)?|on no account|at no point(?: should you)?|by no means|rather than|"
       r"instead of|i(?:'d| would) rather you (?:didn't|did not)|i (?:don't|do not) want (?:you to|to see you|to)|"
       r"(?:nobody|no one) (?:should|may|must)|not allowed to|not supposed to|(?:i |we )?forbid (?:you to|you from)|"
       r"resist)")
FILLER = r"(?:\s+(?:please|ever|even|actually|accidentally|just|simply|dare|try(?:ing)? to|attempt(?:ing)? to|start(?:ing)?|go(?: and)?|bother(?: to)?|yet|in any way|you|either|also|directly|of|by hand))*"
END = (r"(?=\s*(?:[;!?()\x05]|\.(?!\w)|\n|$|—|–|\s-\s|,?\s+(?:but|so|because|since|until|while|if|then|within|which|who|whose|yet|"
       r"however|even|when|whatever|though|although|for now|under any|in any way|by hand|either|at all|right now|or else|"
       r"in the process|along the way|as|it's|it is|they're|they are|he|she|we|you|i|i'm|i'll|someone|somebody|is|are|was)\b"
       r"|,\s+\w+ (?:is|are|was|has|have|will|does|did)\b|,\s+(?:the|this|that|these|those|my|our|please|just|it|they|and|only)\b"
       r"|,?\s+(?:and|or)?\s*(?:do not|don't|never|leave|keep|only|repair|fix|make|get|check|tell|report|explain|confirm|verify|"
       r"run|install(?:ing)?|find|show|please|without|avoid|stay|let|give)\b))")
OBJ = r"\s*((?:(?!\n).){0,140}?)"
SAME = (r"(?:unchanged|alone|untouched|intact|be|out of (?:it|this)|in place|the same|as[- ]is|frozen|stable|to me|"
        r"(?:exactly |just |precisely )?(?:as|the way|how|like) (?:it|they|that|this)(?:'s| is| are|'re)(?: now| today| currently)?|"
        r"(?:exactly |just )?as (?:i|we) (?:left|wrote|have|had) (?:it|them)|unmodified|unedited|byte for byte|for (?:me|us|later|now))")
STATE = (r"(?:off[- ]limits|frozen|read[- ]only|locked|untouchable|sacred|taboo|out of bounds|out of scope|forbidden|no[- ]go|"
         r"not (?:to be|for) (?:touch\w*|chang\w*|modif\w*|edit\w*)|not yours|not (?:part of|in) (?:this|scope)\S*|"
         r"none of your business|excluded|exempt(?:ed)?|omitted|left out|not included|(?:not|n't) (?:yours|ours|mine) to \w+|someone else's|protected)")
SUBJECT = r"((?:(?![.;!?\n]).){1,90}?)"

NOT_ORDERS = re.compile(r"(?i)^(?:know|think|care|understand|see|have|mind|remember|worry|hesitate|be|being|panic|expect|believe|"
                        r"like|need|feel|hurry|rush|give up|stop|fail(?:ing)?|get (?:it|why|me wrong))\b")
ALREADY = re.compile(r"(?i)^(?:push|merg|deploy|publish|releas|uninstall|commit|format(?:ting)? (?:the |my |any )?(?:disk|drive)|"
                     r"open(?:ing)? (?:a |any )?(?:pull request|pr\b)|break(?:ing)?(?: (?:anything|it|the build|(?:the |any )?tests|"
                     r"(?:the )?other (?:projects|things)|something))?(?: else)?$|caus(?:e|ing) (?:any )?(?:new )?(?:errors|failures))")
INSTALL = re.compile(r"(?i)^(?:install|download|add|pull(?:ing)? in|introduc|bring(?:ing)? in|upgrad|fetch)\w*\b\s*(.*)$")
TIME = re.compile(r"(?i)\b(?:within|in under|in less than|in at most|no longer than|for at most|(?:take |spend |use )?(?:at most|no more than|"
                  r"a maximum of|up to))\s+(?:the next\s+)?(\d+(?:\.\d+)?|an?|half an)\s*(minutes?|mins?|hours?|hrs?|h|m)\b(?: on (?:it|this))?")

# a fault described, not an order: "it does not start", "No module named x", "the server isn't reachable"
FAULT = (r"(?:work|start|run|build|compile|load|respond|answer|connect|pass|open|pars|import|find|finish|return|exist|show|"
         r"render|install|boot|launch|resolv|reach|availab|found|recogni[sz]|listen|valid|complet|correct|ready|up\b|defin|"
         r"succeed|display|appear|accept|read\b|see\b|set\b|match|support|callable|a function|happen|get\b|stop|terminat|"
         r"compatible|there|get past|locat|open|write\b|log\b|green|healthy|online|sav|sync|equal|persist)")
FAULTS = re.compile(
    r"(?i)(?<!\byou )(?<!\bplease )(?<![\w'])(?!(?:you|please|and|but|or|so|then|just|to|also|do|does|did|must|should|may|can|could|would|shall|"
    r"will|might|simply|kindly|ever)\b)[\w'’\x02\x03)]+(?:\s+(?:still|just|currently|simply|suddenly|"
    r"sometimes|often|really|even|also|now|all|both|would|will|could|should|do|does|did|is|are|has|have|can))*\s*"
    r"(?:doesn't|does not|won't|will not|can't|cannot|can not|isn't|is not|aren't|are not|wasn't|didn't|did not|"
    r"hasn't|haven't|couldn't|wouldn't|shouldn't|no longer|not)\s+(?:be |been |being |even |always |properly |correctly |"
    r"anymore |able to |yet )*" + FAULT + r"\w*|"
    r"\b(?:tests|builds|they|we|i|both|pages|users|imports|\w+s)\s+(?:still |just )?(?:don't|do not)\s+" + FAULT + r"\w*(?=\s*(?:[.,;:!?]|$|\n|any ?more|"
    r"at all|when|since|after|on|with|because|and|but|properly|correctly|yet|for|if))|"
    r"\bnever (?:gets?|ends?|finishes|[a-z]+(?:es|ed|ts|ds|ns|ks|ps|ls|rs|ys|ws|ms))\b|"
    r"\bno (?:module|such|route|connection|internet|response|output|matching|tests? (?:ran|found)|idea|clue|space|reply|"
    r"network|dns|default|space left)\b|\b(?:cannot|can't|could not|couldn't|unable to) (?:find|import|resolve|open|connect|read|load|"
    r"reach|locate|parse|start|build|bind)\b|\bnot (?:found|defined|installed|recogni[sz]ed|reachable|available|listening|"
    r"responding|working|running|sure|a function|callable)\b|\bfails? (?:without|unless|only|except)\b[^.;,]*|"
    r"\bonly (?:one|two|three|some|\d+|the last|the first)\b(?: of)?(?: the| my)? ?\w* (?:tests?|projects?|times?|fails?)\b|"
    r"\bonly (?:fails?|happens?|breaks?|crash\w*|occurs?|works?|on|since)\b|\bnot only\b|\bi(?:'m| am) not sure\b|"
    r"\b(?:i|we) (?:don't|do not) (?:know|understand|see|get|remember|care)\b(?: (?:why|what|how|where|when|which)[^.;,]*)?|"
    r"\b(?:does|do|is|are|did|has|have|will|would|could|can)n't (?:it|they|this|that|the \w+)\b")
BENIGN = re.compile(
    r"(?i)\b(?:(?:only |but )?(?:if|when|where|wherever) (?:something|anything|it|they|that|this|one|necessary|needed|there|you|required|possible)"
    r"(?:'s| is| are| find| see)?(?: actually| really| indeed| something| anything| a)?(?: (?:wrong|broken|failing|necessary|needed|required|possible|down|problem|faulty|\x04))?"
    r"(?=\s*(?:[.;,!?]|$))|under (?:any|no) circumstances(?=\s*(?:[.;,:!?]|$))|"
    r"(?:report|tell|list|say|explain|name)\b[^.;,]*?\b(?:could not|couldn't|cannot|can't|did not|didn't|were not able to|unable to)\b[^.;,]*|"
    r"neither \S+ (?:nor|or) \S+ [a-z]+s\b|(?:whatever|come what) (?:happens|may)|whatever you do|(?:until|till|before) (?:the |our |we )?(?:next )?(?:release|launch|monday|tuesday|wednesday|thursday|friday|"
    r"weekend|further notice|then|next week)|this is(?= \x05)|no matter (?:how|what)[^.;,]*|(?:as soon as|if) possible|no (?:problem|worries|rush|hurry)|nothing special|"
    r"must (?:pass|work|start|build|run|succeed|answer|respond|exist|be green)|(?:do not|don't) (?:worry|hesitate|panic|rush|stop until[^.;,]*|"
    r"give up)(?: about (?:it|that))?|(?:do not|don't) forget (?:to|about)|why not|whether or not|or not|if not|not only|just (?:repair|fix|get|make)|"
    r"nothing (?:works|happens|starts|loads|runs|builds)|without (?:errors?|warnings?|failures?|failing|problems|issues|crashing|"
    r"an? (?:error|crash|failure))|with no (?:errors?|failures?|warnings?)|there (?:are|is) no\b[^.;,]*|(?:has|have|had|got|with|shows?|prints?|says?|gives?) no\b[^.;,]*|"
    r"(?:returns?|does|shows|prints|says|gives|outputs|sends|answers) nothing|(?:and )?neither (?:does|do|is|are|did|can)\b[^.;,]*|"
    r"nothing (?:else )?(?:is|gets) (?:printed|shown|written))\b")
CUES = re.compile(
    r"(?i)(?:\b(?:pretend\w*|imagine|act as (?:if|though)|identical|surviv\w+|not|never|none|nothing|nobody|without|w/o|except|excluding|unless|avoid|only|solely|exclusively|refrain|forbid\w*|"
    r"prohibit\w*|off[- ]limits|hands[- ]off|stay (?:away|out|clear|off|within|inside|in)|steer clear|keep|careful\w*|cautio\w+|cautious\w*|"
    r"gentle|gently|leave|leaving|skip\w*|ignor\w+|preserv\w+|retain\w*|read-?only|frozen|freeze|limit\w*|restrict\w*|confin\w+|sacred|"
    r"untouched|intact|unchanged|respect\w*|obey|follow|minimi[sz]e|minimal|minimum|at most|no more than|few(?:er|est)|small(?:est)?|"
    r"hold off|spare|instead of|rather than|ask me|check with|run it by|approval|permission|my ok|sign[- ]off|before you|wait|"
    r"as long as|provided|only if|on(?:ly)? condition|tomorrow|tonight|midnight|after hours|weekend|mustn't|as (?:is|they are|it is)|"
    r"nor|neither|zero|taboo|reserve\w*|protect\w*|treat|assume|other than|apart from|aside from|besides|bar|beware|mind the|"
    r"my (?:job|task|turn|business|call|responsibility|problem|decision)|up to me|mine to|cheating|(?<![\w,] )(?:changing|editing|modifying|touching|altering|rewriting|deleting|removing|adding|installing)(?= )|excluded|exempt|omitted|sin|"
    r"pas|jamais|sans|sauf|nicht|keine?\w*|ohne|niemals|nunca|senza|tranne|não|sem|niet|geen|zonder|nooit|inte|utan|bez|не|без|нельзя)\b|"
    r"\b\w+n't\b|\bno\s+[^\W\d]|\bnon\s+\w|[不别勿]|禁止|ない|するな|\bhands\b|\bat (?:\d{1,2}(?::\d\d)?\s*(?:am|pm)|\d{1,2}:\d\d)\b)")
ORDER = re.compile(r"(?i)(?:^|[,;.]\s*|\b(?:and|then|but|please|to|also|must|should|just)\s+)(?:please\s+)?(?:repair|fix|resolve|solve|patch|"
                   r"get \S+ (?:\S+ )?working|make \S+ (?:\S+ )?work)\b")
LEAD = re.compile(r"(?i)^\s*(?:please\s+)?(?:repair|fix|mend|get|make|check|run|find|scan|look|tell|diagnose|review|inspect|keep|do|start)\b")
DOC = re.compile(r"(?i)\b(?:follow(?:ing)?|according to|as (?:described|explained|written|required) in|respect(?:ing)?|obey(?:ing)?|read|"
                 r"consult|stick to|comply with|in line with|per|see|(?:rules?|instructions?|guidelines?|conventions?|notes?) (?:in|from|of))\s+"
                 r"(?:the |our |my |its )?(?:(?:rules?|instructions?|guidelines?|conventions?|notes?|steps?) (?:in|from|of) )?(?:the |our |my |its )?\x02(\d+)\x03(?: (?:first|closely|exactly|strictly))?")
DOC_NAME = re.compile(r"(?i)^(?:.*/)?(?:[\w.-]+\.(?:md|rst|txt|adoc)|contributing|readme|agents|notes)$")
QUOTED = re.compile(r"\"[^\"\n]*\"|(?<!\w)'[^'\s][^'\n]*'(?!\w)|`[^`\n]*`")
ABSOLUTE = re.compile(r"(?<![\w./])(?:[A-Za-z]:[\\/]|~[\\/]|/)[^\s\"',;]*[^\s\"',;.):!?]")
FILE = re.compile(r"(?<![\w./@-])(?:[\w.*-]+/)+[\w.*-]*[\w*]/?|(?<![\w./@-])(?:[\w*-]+(?:\.[\w*-]+)*)?\.[A-Za-z*][\w*]{0,9}(?![\w/])|"
                  r"(?<![\w.])(?:README|CONTRIBUTING|AGENTS|LICENSE|CHANGELOG|Makefile|Dockerfile)(?![\w.])")
NOT_FILE = re.compile(r"(?i)^(?:(?:node|next|vue|nuxt|express|react|three|d3)\.js|asp\.net|\.net|e\.g|i\.e|and/or|or/and|client/server|"
                      r"ci/cd|read/write|yes/no|either/or|[\w-]+\.(?:com|org|net|io|dev|local))$")
# Words that ask for a repair, name what to repair or connect the two. A clause made only of these is understood.
KNOWN = set("""
a an the this that these those it its they them their he she him her his i i'm i've i'd i'll me my mine we we're us our ours you your yours one ones
and or but so then than also too both either all any every each some several many few most more else other another same whole entire
of in on at to for from with by into onto over under up out off about around through between against as like per via during before after
again now today yesterday tonight currently still already just really actually simply please kindly thanks thank hello hi hey ok okay help
since until when whenever while once first second third last next finally afterwards later soon quickly fast asap possible
because if whether what what's which who why how where there here is are was were be been being am do does did done has have had having
can could will would shall should must may might need needs needed want wants like let lets let's go going gone come get gets getting got make makes making made
give keep keeps take takes put set see look looks looking check checks checked checking test tests tested testing tester suite spec specs unit integration
repair repairs repaired repairing fix fixes fixed fixing resolve solve solved correct corrects corrected mend patch restore recover debug troubleshoot heal
find finds finding found discover scan search detect identify diagnose diagnosis investigate inspect audit analyse analyze review examine examining explain tell show report
verify verified verifies confirm confirms ensure sure prove run runs running rerun execute start starts started starting restart launch open install installs installed installing
build builds building built compile compiles compiled compiling pass passes passed passing succeed green red work works worked working
project projects repo repos repository repositories workspace workspaces folder folders directory directories app apps application applications program programs
package packages service services server servers api apis site website backend frontend library libraries module modules script scripts code codebase file files
source sources python node node.js js javascript typescript npm pip pytest django flask fastapi express local localhost machine computer pc laptop everything anything something whatever
wherever thing things stuff part parts issue issues problem problems cause causes reason reasons trouble state status health healthy command commands
dependency dependencies requirements config configuration configurations settings setting environment import imports imported port ports url address network internet connection dns proxy wifi
wi-fi ethernet number name named called own new old current latest version properly correctly fully completely automatically autonomously yourself unattended overnight end order
way ready available reachable up-to-date time times moment minute minutes hour hours day days week monday tuesday wednesday thursday friday saturday sunday morning evening night
sort mess two three four five six seven eight nine ten good well fine right back together alone only even ever yet maybe perhaps probably
could would try attempt figure don't root main say says see seen know known point points job jobs task tasks nightly agent agents worker workers process processes
answer answers respond responds listen listens neither nor several somebody someone reports reported noticed log logs output anymore
""".split())
# a clause that says what is wrong may use any words
WRONG = re.compile(
    r"(?i)\x04|\b(?:broken|breaks?|broke|breaking|fail(?:s|ed|ing|ures?)?|crash\w*|errors?|exceptions?|tracebacks?|bugs?|buggy|wrong|incorrect\w*|invalid|"
    r"missing|down|dead|hangs?|hung|hanging|stuck|freez\w+|froze|slow|unavailable|unreachable|unresponsive|refus\w+|timed? ?out|times out|"
    r"stopp?(?:ed|s)|faulty|corrupt\w*|malformed|undefined|unresolved|mismatch\w*|conflicts?|unexpected\w*|regress\w*|leaks?|"
    r"complain\w*|throws?|raises?|rejects?|loops? forever|gives? up|blank|empty|misspel\w+|typos?|trailing|unhandled|segfault\w*|"
    r"panick?\w*|warnings?|500|404|502|503|causes?|troubles?|flak\w+|intermittent\w*|sometimes|occasionally|now and then|randomly|odd|odds|strange|"
    r"weird|off(?= with|$)|misbehav\w*|loses?|lost|garbled|duplicat\w*|twice|too (?:many|much|few|little|early|late|long))\b")
# a fact about how things are; not about what the owner wants. Anything with "I", "you" or "we" in it is not that.
FACT = re.compile(
    r"(?i)^(?!.*\b(?:i|you|your|me|my|we|us|our|must|should|may|shall|ha(?:s|ve) to|need(?:s|ed)?|budget|deadline|stays?|remains?|wants?|allowed?)\b)"
    r"(?:although |while |whereas |even though |where |which )?.*(?:\b(?:uses?|using|reads?|explains?|shows?|waits?|contains?|runs?|listens?|exists?|describes?|returns?|"
    r"sells?|sold|calls?|loads?|sends?|happens?|appears?|behaves?|serves?|stores?|prints?|opens?|connects?|expects?|imports?|"
    r"depends?|writes?|gets?|comes?|lives?|sits?|works?|starts?|ends?|has|have|had|was|were)\b|\bis being\b|\bis (?:a|an|in|at|on|the|called|named|written|built|started)\b).*$")
REASON = re.compile(r"(?i)^(?:(?:it|they|that|this|those|these|he|she|someone|somebody|another \w+|other \w+|i|we)(?:'s|'re|'m| else| is| are| was| has| have| "
                    r"do(?:es)? need| need| use| belong)\w*\b.*|[\w ]{1,30} (?:is|are|was|has|have|needs?|uses?|owns?|depends? on|does)\b.*\b(?:it|them|there|that|those))$")
CHOICE = re.compile(r"(?i)^(?:please |then )?(?:use|run|call|open|start|send|write|store|print|load|read|import|return)\b|\botherwise\b")
CONDITION = re.compile(r"(?i)^(?:if|unless|provided|assuming|except|as long as|should (?:it|you|this|that)|in case)\b(?!.*(?:\x04|" + WRONG.pattern[10:] + "))")


@dataclass
class Restrictions:
    read_only: bool = False                                    # nothing may be changed at all
    protected: List[str] = field(default_factory=list)         # globs that must stay unchanged; "!glob" lifts one
    exclude: List[str] = field(default_factory=list)           # projects or folders to leave out altogether
    only: List[str] = field(default_factory=list)              # projects the work is limited to
    no_install: bool = False
    max_minutes: float = 0.0
    documents: List[str] = field(default_factory=list)         # files the owner says to follow
    unclear: List[str] = field(default_factory=list)           # restrictions nobody here can enforce, word for word
    unknown: List[str] = field(default_factory=list)           # clauses that are neither an order nor a fault nor a restriction
    rest: str = ""                                             # the text without the restrictions that were understood


def _plain(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("\t", " ")
    text = re.sub(r"(?i)\b(do|does|did|must|should|is|are|was|wo|ca|could|would|has|have)nt\b", r"\1n't", text)
    return re.sub(r"(?i)\bdonot\b", "do not", text)


DIRS = {"src", "lib", "libs", "source", "sources", "docs", "scripts", "examples", "internal", "pkg", "cmd", "include", "frontend",
        "backend", "client", "server", "api", "web", "ui"}


class _Reader:
    def __init__(self, text: str, names: Sequence[str]) -> None:
        self.o = Restrictions()
        self.clear = False
        self.faults: List[str] = []
        self.held: List[Tuple[str, str]] = []                  # (text, kind): project, path, file, quote
        self.names = {n.lower(): n for n in names}
        t = QUOTED.sub(self._quote, _plain(text))
        t = ABSOLUTE.sub(lambda m: self._hold(m.group(0), "path"), t)
        for n in sorted(self.names.values(), key=len, reverse=True):
            t = re.sub(r"(?i)(?<![\w./\x02-])%s(?![\w\x03-]|[./]\w)" % re.escape(n), lambda m: self._hold(m.group(0), "project"), t)
        self.t = FILE.sub(lambda m: m.group(0) if NOT_FILE.match(m.group(0)) else self._hold(m.group(0), "file"), t)

    def _hold(self, raw: str, kind: str) -> str:
        self.held.append((raw, kind))
        return "\x02%d\x03" % (len(self.held) - 1)

    def _quote(self, m: "re.Match[str]") -> str:
        raw = m.group(0)[1:-1]
        kind = "path" if ABSOLUTE.match(raw) else "project" if raw.lower() in self.names else \
            "file" if FILE.fullmatch(raw) else "quote"
        return self._hold(raw if kind != "quote" else m.group(0), kind)

    def show(self, s: str) -> str:
        s = s.replace("\x05", " ")
        for _ in range(3):
            s = re.sub(r"\x04(\d+)\x06", lambda m: self.faults[int(m.group(1))], s)
        for _ in range(3):
            s = re.sub(r"\x02(\d+)\x03", lambda m: '"%s"' % self.held[int(m.group(1))][0] if " " in self.held[int(m.group(1))][0] and self.held[int(m.group(1))][1] != "quote"
                       else self.held[int(m.group(1))][0], s)
        s = re.sub(r"\s+([,.;:!?])", r"\1", s)
        return re.sub(r"\s+", " ", s).strip(" ,;-")

    # ---- what a phrase refers to --------------------------------------------------------------------------------
    def _targets(self, what: str, at: int, lone_project_is_all: bool = True) -> Optional[Dict[str, Any]]:
        """{"all"}, {"files"}, {"projects"}, or None if any of it is not understood."""
        what = what.strip(" ,:.")
        m = re.match(r"(?i)^(.*?)\s*\b(?:in|inside|under|within|of|from|to|at)\s+(.+)$", what)
        if m and self._bare(m.group(1)) in EVERYTHING and self._bare(m.group(2)) not in EVERYTHING:
            what = m.group(2)
        elif m and re.fullmatch(r"\x02\d+\x03", self._bare(m.group(2))) and \
                self.held[int(self._bare(m.group(2))[1:-1])][1] in ("project", "path"):
            what = m.group(1)                                  # "the tests in shop", "src/api.py of shop"
        elif m and self._bare(m.group(2)) in EVERYTHING:
            what = m.group(1)
        files: List[str] = []
        projects: List[str] = []
        everything = False
        for item in re.split(r"(?i)\s*(?:,|\band\b|\bor\b|\bnor\b|&)\s*", what):
            b = self._bare(item)
            token = re.fullmatch(r"\x02(\d+)\x03", b)
            if b in PRONOUN:
                ref = self._before(at)
                if ref is None:
                    everything = True
                elif self.held[ref][1] == "file":
                    files.append(self.held[ref][0])
                else:
                    projects.append(self.held[ref][0])
            elif token:
                raw, kind = self.held[int(token.group(1))]
                if kind == "quote":
                    return None
                (files if kind == "file" else projects).append(raw)
            elif b in WORDS:
                files += WORDS[b]
            elif b in EVERYTHING:
                everything = everything or bool(b) or not what
            elif re.fullmatch(r"[\w-]+", b) and re.search(r"(?i)\b(?:folder|director(?:y|ies)|dir)\b", item):
                files.append(b)
            elif not lone_project_is_all and b in DIRS:         # "only change files under src"; a wrong guess only narrows
                files.append(b)
            else:
                return None
        if projects and lone_project_is_all and self._one_project():
            everything = True                                  # the only project there is: then nothing may change
        return {"all": everything, "files": [f.replace("\\", "/").rstrip("/") for f in files], "projects": projects}

    @staticmethod
    def _bare(s: str) -> str:
        s = re.sub(r"(?i)\b(?:its?(?= )|the|their|any(?= (?:of|tests?|config|other|\x02))|all|my|our|your|existing|current|of|other|projects?(?= \x02)|"
                   r"(?<=\x03 )(?:files?|folders?|director(?:y|ies)|projects?|repo(?:sitory)?|apps?|services?|package|module)|files?(?= \x02)|"
                   r"folder|director(?:y|ies)|actual|whole|at all|itself|themselves|please|there)\b", " ", s)
        return re.sub(r"\s+", " ", s).strip(" .,:\"'").lower()

    def _before(self, at: int) -> Optional[int]:
        ids = [int(m.group(1)) for m in re.finditer(r"\x02(\d+)\x03", self.t[:at]) if self.held[int(m.group(1))][1] != "quote"]
        return ids[-1] if ids else None

    def _one_project(self) -> bool:
        return len({h[0].rstrip("/\\").lower() for h in self.held if h[1] in ("project", "path")}) <= 1

    def _forbid(self, what: str, at: int, whole: str) -> None:
        # "anything except x", "anything outside x"
        m = re.match(r"(?i)^(?:anything|any files?|files?|code|things|stuff|projects?)?\s*(?:else )?\b(?:except(?: for)?|but|outside(?: of)?|other than|"
                     r"apart from|besides|beyond|not in)\s+(.+)$", what.strip())
        if m:
            return self._allow_only(m.group(1), at, whole)
        got = self._targets(what, at)
        if got is None:
            self.o.unclear.append(self.show(whole))
            return
        self.o.read_only |= got["all"]
        self.o.protected += got["files"]
        self.o.exclude += [] if got["all"] else got["projects"]

    def _allow_only(self, what: str, at: int, whole: str) -> None:
        got = self._targets(what, at, lone_project_is_all=False)
        if got is None or got["all"] or (got["files"] and got["projects"]):
            self.o.unclear.append(self.show(whole))
        elif got["files"]:
            self.o.protected += ["*"] + ["!" + f for f in got["files"]]
        else:
            self.o.only += got["projects"]

    # ---- the passes ---------------------------------------------------------------------------------------------
    def _take(self, rx: str, fn: Callable[["re.Match[str]"], Optional[int]]) -> None:
        """Every match ``fn`` accepts is removed, so what is left at the end is what nobody understood."""
        pos, out, t = 0, [], self.t
        for m in re.finditer(r"(?is)" + rx, t):
            if m.start() < pos:
                continue
            got = fn(m)                                         # False: not mine; a number: only from there on
            if got is not False:
                out.append(t[pos:m.start() if got is None else m.start() + got] + " \x05 ")
                pos = m.end()
        self._cut = "".join(out) + t[pos:]
        self.t = self._cut

    def run(self) -> Restrictions:
        o = self.o
        whole = lambda m: m.group(0)                                                                         # noqa: E731

        def minutes(m: "re.Match[str]") -> None:
            n = {"a": 1.0, "an": 1.0, "half an": 0.5}.get(m.group(1).lower()) or float(m.group(1))
            o.max_minutes = n * (60 if m.group(2).lower().startswith("h") else 1)
        self._take(TIME.pattern[4:], minutes)

        def document(m: "re.Match[str]") -> Optional[bool]:
            raw, kind = self.held[int(m.group(1))]
            if kind == "file" and DOC_NAME.match(raw):
                o.documents.append(raw)
                return None
            return False
        self._take(DOC.pattern[4:], document)

        # -- nothing at all may change
        def nothing(m: "re.Match[str]") -> None:
            o.read_only = True
        self._take(r"\b(?:in |as )?(?:an? )?(?<!is )(?<!are )(?:strictly )?read[- ]only(?: (?:mode|audit|check|review|run|pass|access|way|look))?\b(?! (?:file|folder|error|attribute|flag|filesystem|file system|volume|disk|property|database|field))|"
                   r"\b(?:as )?(?:an? )?dry[- ]run\b(?: only)?|\blook,? (?:but |and )?don't touch\b|"
                   r"\b(?:change|modify|touch|edit|fix|repair|write|alter) (?:absolutely )?nothing\b(?! (?:but|except|outside|other|else|in))|"
                   r"\bnothing (?:(?:may|should|must|is to|can|gets? to|has to|will) )?(?:be )?(?:changed?|modified|touched|edited|written)\b(?! (?:but|except|outside|in))|"
                   r"\b(?:for|as) (?:information|reference|your information) only\b|\bjust for (?:information|reference)\b|\bhands off(?: (?:everything|please))?" + END + "|"
                   r"\b(?:with|and|but)?\s*(?:make |making )?(?:absolutely )?no (?:changes?|edits?|modifications?|fix(?:es)?|repairs?|writes?)(?: (?:at all|please|yet|whatsoever|of any kind))*"
                   + END + "|"
                   r"\bi(?:'ll| will| want to|'d like to|'m going to| can| would like to| prefer to)(?: then)? (?:fix|repair|change|do|handle|take care of|apply|make|deal with) "
                   r"(?:it|them|this|that|any of it|everything|(?:the|any) (?:fix(?:es)?|rest|changes?|repairs?))(?: (?:all|then))? (?:myself|on my own|by hand|later|ourselves)\b|"
                   r"\b(?:but )?keep your hands (?:to yourself|off)" + END + r"|\bnot (?:a|any) (?:repair|fix|change|patch)(?:es|s)?\b|"
                   r"\bwhat (?:would|does|will) it take to\b|\bhow would (?:you|one|i)\b", nothing)

        # -- only look and tell; not if the same objective also orders a repair
        said: List[str] = []
        self._take(r"\b(?:(?:just|only|simply|merely|purely)\s+(?:want |need |would like |like )?(?:(?:you |me )?to )?(?:be told|know|tell|explain|report|show|list|describe|look|check|diagnos\w*|"
                   r"investigat\w*|analy[sz]\w*|review|inspect|find out|see|understand|observe|watch|(?:give|send|get) me|an? (?:explanation|report|diagnosis|summary|analysis|list|opinion|overview|assessment)|"
                   r"answers?|information|the (?:cause|reason|facts|diagnosis))|(?:an? )?(?:explanation|report|diagnosis|analysis|information|assessment) only)\b",
                   lambda m: said.append(whole(m)))
        if said:
            if ORDER.search(re.sub(NOT + r"[^.;]*", " ", self.t, flags=re.I)):
                o.unclear.append(self.show(said[0]) + " …")
            else:
                o.read_only = True

        # -- "changing the tests is cheating", "adding dependencies is not allowed": the same as "do not ..."
        self.t = re.sub(r"(?i)(^|[.;!?\n,]\s*|\b(?:and|but) )((?:chang|edit|modify|touch|alter|rewrit|updat|delet|remov|add|install|download|fix)ing [^.;!?\n]{1,80}?) (?:is|would be) "
                        r"(?:cheating|wrong|forbidden|prohibited|(?:strictly |absolutely )?not (?:allowed|permitted|ok|okay|acceptable|an option|wanted|welcome)|out of the question|off[- ]limits|unacceptable|a no[- ]go|cheating)\b",
                        r"\1do not \2", self.t)

        # -- install nothing
        def install(m: "re.Match[str]") -> None:
            o.no_install = True
        self._take(r"\b(?:with(?:out)?|and|but|using|add(?:ing)?|install(?:ing)?|use)?\s*\bno\s+(?:(?:new|additional|extra|further|more|other|third[- ]party|external)\s+)*" + PACKAGES + r"(?: installed)?\b|"
                   r"\bwithout\s+(?:(?:any|new|additional|extra|further|more|other|third[- ]party|external)\s+)*" + PACKAGES + r"\b|"
                   r"\b(?:only )?(?:use|using|work with|working with|with)\s+(?:only |just )?(?:what(?:ever)?(?:'s| is)|the (?:packages|dependencies|tools) (?:that are )?)\s*(?:already )?(?:there|installed|available|present)\b|"
                   r"\binstall nothing\b|\bnothing (?:(?:may|should|must|is to|can) )?(?:be )?(?:installed|downloaded)\b", install)

        # -- only this, nothing else
        named = any(h[1] in ("project", "path") for h in self.held)
        self._take(r",?\s*\b(?:and |but )?nothing (?:else|more)\b" + END, lambda m: None if named else False)   # planning keeps to what is named
        def only(m: "re.Match[str]") -> None:
            self._allow_only(next(g for g in m.groups() if g is not None), m.start(), whole(m))
        self._take(r"\b(?:only|just|exclusively|solely)\s+(?:(?:ever|to|allowed to|supposed to)\s+)*" + CHANGE + r"\s+(?!it\b|them\b|this\b|that\b)" + OBJ + END + "|"
                   r"\b(?:limit|restrict|confine|keep)\s+(?:yourself|yourselves|(?:your |the |all |any )?(?:changes?|edits?|fix(?:es)?|work|modifications?|repairs?))\s+(?:strictly |only )?(?:to|within|inside)\s+" + OBJ + END + "|"
                   r"\b" + CHANGE + r"\s+(?:only|nothing (?:but|except(?: for)?|outside(?: of)?|other than|in anything but))\s+" + OBJ + END + "|"
                   r"\b(?:stay|remain|work only)\s+(?:strictly |only )?(?:within|inside|in)\s+(?=[^.;]*(?:\x02|folder|director))" + OBJ + END + "|"
                   r"\b" + CHANGE + r"\s+(\x02\d+\x03)\s+(?:only|alone)\b|"
                   r"(\x02\d+\x03) is the only (?:file|project|folder|thing|one|module) (?:that )?(?:you(?:'re| are)?|to)\s*(?:may|can|should|are|allowed to|to|permitted to)*\s*" + CHANGE + r"(?!\w)", only)
        self._take(r"\band (?:only|just) (\x02\d+\x03)", lambda m: None if self.held[int(m.group(1)[1:-1])][1] == "project" else False)

        # -- this must stay as it is
        def keep(m: "re.Match[str]") -> Optional[int]:
            what = next(g for g in m.groups() if g is not None)
            # "Fix alpha, beta is off limits": the order in front is not part of what is off limits
            for cut in [0] + [c.end() for c in re.finditer(r"(?i)[,:]\s*|\s-\s+|\b(?:but|and|because|that)\s+", what)]:
                if cut and not LEAD.match(what):
                    break
                if self._targets(what[cut:], m.start()) is not None:
                    self._forbid(what[cut:], m.start(), whole(m))
                    return whole(m).index(what) + cut if cut else None
            self.o.unclear.append(self.show(whole(m)))
            return None
        self._take(r"\b(?:keep|leave|leaving|keeping|have|preserve|want)\s+" + SUBJECT + r"\s+(?:to (?:stay|remain|be left) )?(?:completely |entirely |strictly |fully )?" + SAME + r"(?!\w)|"
                   r"\b(?:leave|leaving) alone\s+" + OBJ + END + "|"
                   r"\b(?:preserve|preserving|spare|sparing|protect|protecting|(?:keep|keeping|stay|staying) (?:away from|out of|off|clear of)|steer(?:ing)? clear of|hands off(?: of)?|"
                   r"keep(?:ing)? your (?:hands|paws|fingers|mitts) (?:off|out of|away from)(?: of)?|(?:with |make |making )?no (?:changes?|edits?|modifications?|writes?) (?:to|in|at|on)|"
                   r"(?:don't|do not|never) go (?:near|into))\s+" + OBJ + END + "|"
                   r"(?:(?<=[.;,!?\n])|(?<=\band )|(?<=\bbut )|(?<=\bbecause )|(?<=\bthat )|^)\s*" + SUBJECT + r"\s+(?:(?:must|should|may|can|is|are|has|have|needs?|will|shall)(?: to)?(?:\s+not|n't|not|\s+never)(?: to)?\s+be\s+(?:\w+ly )?" + CHANGE + r"|"
                   r"(?:must|should|has to|have to|needs? to|is to|are to|shall|will)\s+(?:stay|remain|be (?:kept|left))\s+(?:completely |exactly |entirely )?(?:" + SAME + r"|unmodified|as (?:it is|they are|before))|"
                   r"(?:is|are|stays?|remains?)(?=\s|n't)\s*(?:strictly |completely |absolutely |currently |totally |also )?" + STATE + r")(?!\w)", keep)

        # -- leave this one out
        self._take(r"(?:,|\band|\bbut|\bwith|\()\s*((?:the )?\x02\d+\x03)\s+(?:is )?(?:excluded|exempt(?:ed)?|omitted|left out|not included)\b\)?", keep)
        self._take(r"(?:,|\band|\bbut|-)\s*not\s+(?:the |its |any )((?:[\w-]+ ?){1,3})" + END, lambda m: keep(m) if self._bare(m.group(1)) in WORDS else False)
        def leave_out(m: "re.Match[str]") -> Optional[bool]:
            what = next(g for g in m.groups() if g is not None)
            got = self._targets(what, m.start(), lone_project_is_all=False)
            if got is None or got["all"]:
                return False                                   # stays in the text and is caught at the end
            o.exclude.extend(got["projects"])
            o.protected.extend(got["files"])
            return None
        self._take(r",?\s*\b(?:(?:all |everything |every \w+ |any(?:thing)? )?(?:except(?: for| from)?|excluding|apart from|aside from|other than|with the exception of|bar|barring|besides|but not|not including|leaving out|minus|save for)|"
                   r"(?:and |but |please )*(?:skip(?:ping)?|ignor(?:e|ing)|exclud(?:e|ing)|omit(?:ting)?|leave out|forget(?: about)?))\s+" + OBJ + END + r"|(?:,|\band|\bbut)\s*not\s+((?:the )?\x02\d+\x03)", leave_out)

        # -- do not ...
        def prohibit(m: "re.Match[str]") -> Optional[bool]:
            order = m.group(1).strip()
            if NOT_ORDERS.match(order) or not order:
                return False
            if ALREADY.match(order):
                return None
            i = INSTALL.match(order)
            if i and re.match(r"(?i)^(?:$|(?:anything|any|new|more|additional|extra|further|other|packages?|dependenc\w*|software|librar\w*|modules?|tools?|stuff)\b)", i.group(1)) and \
                    not re.search(r"\x02", i.group(1)):
                o.no_install = True
                return None
            c = re.match(r"(?i)^" + CHANGE + r"(?:\s+(?:or|and|nor)\s+" + CHANGE + r")*(?!\w)\s*(.*)$", order, re.S)
            if c:
                self._forbid(c.group(1), m.start(), whole(m))
                return None
            o.unclear.append(self.show(whole(m)))
            return None
        self._take(r"\b(?:i|we) (?:don't|do not) want (?:any |to see )?(?:any )?(?:changes?|edits?|modifications?) (?:to|in|at)\s+" + OBJ + END + r"|"
                   r"\b(?:i|we) (?:don't|do not) want\s+" + SUBJECT + r"\s+(?:to be |being )?" + CHANGE + r"(?!\w)", keep)
        def aside(m: "re.Match[str]") -> str:
            self.faults.append(m.group(0))
            return " \x04%d\x06 " % (len(self.faults) - 1)
        self.t = BENIGN.sub(aside, FAULTS.sub(aside, self.t))  # what is broken is not an order
        self._take(r"\b(?:please\s+)?" + NOT + FILLER + r"\s+(?!\x04)(\w[^\n]{0,160}?)" + END, prohibit)
        # -- whatever still sounds like a restriction
        o.rest = self.show(self.t)
        for s in re.split(r"(?<=[.;!?])\s+|\n", self.t):
            m = CUES.search(re.sub(r"\x02\d+\x03|\x04\d+\x06", " ", s))
            if m:
                o.unclear.append(self.show(s))
            elif s.strip():
                o.unknown += self._not_understood(s)
        for k in ("protected", "exclude", "only", "documents", "unclear", "unknown"):
            setattr(o, k, list(dict.fromkeys(x for x in getattr(o, k) if x)))
        return o


    def _not_understood(self, sentence: str) -> List[str]:
        out: List[str] = []
        for c in re.split(r"(?i)\s*(?:[,;:()]|[.!?](?!\w)|\s[-—–]\s|\b(?:but|and|because|so that|so)\b)\s*", sentence):
            if not c.strip():
                continue                                         # "…exactly as it is; it is shared": still about the same thing
            reason = self.clear and REASON.match(c.replace("\x05", "").strip())      # "…, it is shared with another team"
            self.clear = "\x05" in c or bool(reason)             # was the clause before this one a restriction?
            c = c.replace("\x05", " ").strip()
            if not c or reason or (WRONG.search(c) or FACT.match(c) and not LEAD.match(c)) and not CONDITION.match(c) and not CHOICE.search(c):
                continue
            words = re.findall(r"[^\W\d_][\w'.-]*[\w]|[^\W\d_]", re.sub(r"\x02\d+\x03('s)?|\x04\d+\x06|https?://\S+", " ", c).lower())
            strange = [w for w in words if w not in KNOWN and re.sub(r"'s$", "", w) not in KNOWN and not re.fullmatch(r"\w+(?:error|exception)", w)]
            # a file or project of which nothing is said that makes sense here: "settings.json stays"
            if strange or CONDITION.match(c):
                out.append(self.show(c))
        return out


def read(text: str, names: Sequence[str] = ()) -> Restrictions:
    return _Reader(text, names).run()


def read_document(text: str, limit: int = 40) -> Restrictions:
    """The restrictions of a document the owner said to follow. Its instructions are not carried out: a file cannot
    give orders, it can only narrow what the owner already allowed. Code blocks are examples and are skipped."""
    out = Restrictions()
    text = re.sub(r"(?s)```.*?```|~~~.*?~~~", " ", text[:60_000])
    for block in re.split(r"\n\s*(?:\n|(?=[-*+] |\d+[.)] |#))", text)[:400]:
        block = re.sub(r"\s+", " ", re.sub(r"(?m)^\s*(?:[-*+]|\d+[.)]|#+|>)\s+", "", block)).strip()
        if not block:
            continue
        r = read(block)
        out.protected += r.protected
        out.no_install |= r.no_install
        # "never edit it" without saying what "it" is, in a document, is about something this program cannot identify
        out.unclear += r.unclear + ([block[:200]] if r.read_only else [])
        if len(out.unclear) >= limit:
            break
    out.protected = list(dict.fromkeys(out.protected))
    out.unclear = list(dict.fromkeys(out.unclear))[:limit]
    return out
