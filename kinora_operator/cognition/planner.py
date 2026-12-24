"""Constraint-based planning: A* search over symbolic world states.

States are maps of fact -> value derived from perception. Operators have
preconditions and effects (STRIPS style). Constraints:
  * permission  - an operator is only usable if its capability is granted;
  * invariants  - facts that no plan may change (e.g. os.architecture, os.installed);
  * risk        - operators above `approval_risk` are marked as needing explicit approval;
                  operators above `max_risk` are excluded; total risk is budgeted.
Edge cost = time cost + w_risk * risk - w_fail * log(P(success)) + w_approval [if approval
needed, since waiting for a human is costly], where P(success)
comes from learned outcome history, so the planner prefers historically reliable routes.
"""
from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Sequence, Set, Tuple


@dataclass(frozen=True)
class PlanOp:
    name: str
    params: Tuple[Tuple[str, Any], ...] = ()
    pre: Tuple[Tuple[str, Any], ...] = ()
    effects: Tuple[Tuple[str, Any], ...] = ()
    cost: float = 1.0          # expected minutes, a measured average once history exists
    risk: float = 0.0          # 0..1, see risk.py
    permission: str = "observe"
    reversible: bool = True
    description: str = ""

    @staticmethod
    def make(name, pre=None, effects=None, params=None, **kw) -> "PlanOp":
        return PlanOp(name, tuple(sorted((params or {}).items())), tuple(sorted((pre or {}).items())),
                      tuple(sorted((effects or {}).items())), **kw)

    @property
    def key(self) -> str:
        return self.name + ("(" + ",".join("%s=%s" % kv for kv in self.params) + ")" if self.params else "")

    def applicable(self, state: Mapping[str, Any]) -> bool:
        return all(state.get(k) == v for k, v in self.pre)

    def apply(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        n = dict(state)
        n.update(self.effects)
        return n


@dataclass
class Step:
    op: PlanOp
    requires_approval: bool
    p_success: float


@dataclass
class Plan:
    goal: Dict[str, Any]
    steps: List[Step] = field(default_factory=list)
    cost: float = 0.0
    risk: float = 0.0
    feasible: bool = True
    reason: str = ""
    expanded: int = 0

    @property
    def requires_approval(self) -> bool:
        return any(s.requires_approval for s in self.steps)

    def to_dict(self) -> Dict[str, Any]:
        return {"goal": self.goal, "feasible": self.feasible, "reason": self.reason,
                "cost_min": round(self.cost, 2), "total_risk": round(self.risk, 3), "expanded": self.expanded,
                "steps": [{"op": s.op.key, "description": s.op.description, "risk": s.op.risk,
                           "reversible": s.op.reversible, "permission": s.op.permission,
                           "requires_approval": s.requires_approval, "p_success": round(s.p_success, 3)}
                          for s in self.steps]}


@dataclass
class Constraints:
    allowed: Set[str]
    invariants: FrozenSet[str] = frozenset({"os.architecture", "os.installed", "os.release"})
    approval_risk: float = 0.45
    max_risk: float = 0.9
    risk_budget: float = 2.5
    approvals_possible: bool = True
    excluded: FrozenSet[str] = frozenset()   # op keys excluded after failure (replanning)


def _freeze(state: Mapping[str, Any]) -> FrozenSet[Tuple[str, Any]]:
    return frozenset((k, v if not isinstance(v, (list, dict)) else repr(v)) for k, v in state.items())


def plan(start: Mapping[str, Any], goal: Mapping[str, Any], ops: Sequence[PlanOp], c: Constraints,
         p_success: Callable[[PlanOp], float] = lambda op: 0.9, w_risk: float = 4.0, w_fail: float = 2.0,
         w_approval: float = 10.0,
         max_expansions: int = 20000) -> Plan:
    goal = dict(goal)
    usable: List[Tuple[PlanOp, float, bool, float]] = []
    rejected: List[str] = []
    for op in ops:
        if op.key in c.excluded:
            continue
        if op.permission not in c.allowed:
            rejected.append("%s: permission '%s' not granted" % (op.key, op.permission))
            continue
        if any(k in c.invariants for k, _ in op.effects):
            rejected.append("%s: would change an invariant" % op.key)
            continue
        if op.risk > c.max_risk:
            rejected.append("%s: risk %.2f exceeds maximum" % (op.key, op.risk))
            continue
        needs = op.risk >= c.approval_risk
        if needs and not c.approvals_possible:
            rejected.append("%s: needs approval, approvals unavailable" % op.key)
            continue
        ps = min(0.999, max(0.01, p_success(op)))
        edge = op.cost + w_risk * op.risk - w_fail * math.log(ps) + (w_approval if needs else 0.0)
        usable.append((op, ps, needs, edge))

    def unmet(st):
        return sum(1 for k, v in goal.items() if st.get(k) != v)
    if unmet(start) == 0:
        return Plan(goal, [], 0, 0, True, "goal already satisfied")
    min_edge = min((u[3] for u in usable), default=1.0)
    max_eff = max((len(u[0].effects) for u in usable), default=1) or 1

    def h(st):
        return unmet(st) * min_edge / max_eff

    counter = itertools.count()
    start_d = dict(start)
    frontier = [(h(start_d), next(counter), 0.0, 0.0, start_d, [])]
    best: Dict[FrozenSet, float] = {_freeze(start_d): 0.0}
    expanded = 0
    while frontier and expanded < max_expansions:
        _, _, g, risk, st, path = heapq.heappop(frontier)
        if unmet(st) == 0:
            steps = [Step(op, needs, ps) for op, ps, needs in path]
            return Plan(goal, steps, sum(s.op.cost for s in steps), risk, True, "ok", expanded)
        expanded += 1
        for op, ps, needs, edge in usable:
            if not op.applicable(st):
                continue
            nst = op.apply(st)
            if nst == st:
                continue
            nrisk = risk + op.risk
            if nrisk > c.risk_budget:
                continue
            ng = g + edge
            key = _freeze(nst)
            if ng < best.get(key, float("inf")):
                best[key] = ng
                heapq.heappush(frontier, (ng + h(nst), next(counter), ng, nrisk, nst, path + [(op, ps, needs)]))
    missing = [k for k, v in goal.items() if start.get(k) != v]
    reason = "no plan satisfies constraints for: " + ", ".join(missing)
    if rejected:
        reason += " | excluded: " + "; ".join(rejected[:6])
    return Plan(goal, [], 0, 0, False, reason, expanded)
