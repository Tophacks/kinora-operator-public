"""python -m kinora_operator.software {engineer,inspect,diff,rename} PATH ..."""
from __future__ import annotations

import argparse
import json
import sys

from .. import confined
from . import SoftwareEngineer, gitflow, markdown, understand
from .advisor import local
from .refactor import rename


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m kinora_operator.software", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("engineer", help="repair the project so its tests pass, on a new local branch")
    e.add_argument("path")
    e.add_argument("--objective", default="")
    e.add_argument("--deliver", choices=("branch", "apply", "patch"), default="branch")
    e.add_argument("--branch", help="branch name (default: generated)")
    e.add_argument("--budget", type=float, default=300, help="seconds for the search")
    e.add_argument("--model-port", type=int, help="ask the model served on this port of this machine when rules and search find nothing sure")
    e.add_argument("--no-tests", action="store_true", help="do not generate tests")
    e.add_argument("--json", action="store_true")
    i = sub.add_parser("inspect", help="architecture, dependencies and Git state; runs nothing from the project")
    i.add_argument("path")
    i.add_argument("--objective", default="")
    d = sub.add_parser("diff", help="symbols touched, dangling names, dependents and tests of a change")
    d.add_argument("path")
    d.add_argument("base", nargs="?", default="HEAD")
    d.add_argument("target", nargs="?")
    n = sub.add_parser("rename", help="rename a function, class or constant everywhere, verified by the project's own tests")
    n.add_argument("path")
    n.add_argument("old")
    n.add_argument("new")
    n.add_argument("--apply", action="store_true", help="write the change (originals are backed up)")
    for c in (e, n):
        c.add_argument("--without-isolation", action="store_true", help="run the project's code with your rights instead of isolated")
    a = p.parse_args(argv)
    if a.cmd in ("engineer", "rename"):
        confined.configure(not a.without_isolation)
        if confined.problem():
            print(confined.problem(at="use --without-isolation"), file=sys.stderr)
            return 1
    if a.cmd == "rename":
        r = rename(a.path, a.old, a.new, a.apply)
        print("".join(e["diff"] for e in r["edits"]) + json.dumps({k: r.get(k) for k in (
            "ok", "outcome", "error", "alias", "mentions", "applied", "backup")}, indent=1))
        return 0 if r["ok"] else 2
    eng = SoftwareEngineer(emit=lambda m: print(m, file=sys.stderr), model=local(a.model_port) if getattr(a, "model_port", None) else None)
    if a.cmd == "inspect":
        print(json.dumps(eng.inspect(a.path, a.objective), indent=1, default=str))
        return 0
    if a.cmd == "diff":
        try:
            print(json.dumps(gitflow.analyse(understand(a.path), gitflow.diff(a.path, a.base, a.target)), indent=1))
        except ValueError as ex:
            print(ex, file=sys.stderr)
            return 2
        return 0
    rep = eng.engineer(a.path, a.objective, a.deliver, a.budget, generate_tests=not a.no_tests, branch=a.branch)
    print(json.dumps(rep, indent=1, default=str) if a.json else markdown(rep))
    return 0 if rep["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
